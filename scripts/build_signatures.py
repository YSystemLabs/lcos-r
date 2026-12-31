#!/usr/bin/env python3
"""Build the hand-authored, typed v2 benchmark. No trajectory data is used."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.core import (
    SemanticSignature, BoolPredicate, GradedPredicate,
    ActionTemplate, Constraint, TypedParam, Predicate,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
OUT_DIR = DATA_DIR / "signatures"

# ── 类型层次（手工设计，基于 AgiBot World 的物体类别） ──
TYPE_HIERARCHY = {
    "object": None,
    "item": "object", "storage": "object", "bin": "storage", "hook": "object",
    "container": "item",
    "surface": "object",
    "tool": "item",
    "food": "item",
    "appliance": "object",
    "clothing": "item",
    "document": "item",
    "furniture": "object",
    "location": "object",
    "agent": "object",
}

# ── 每个领域的特有类型 ──
DOMAIN_TYPES = {
    "domestic": {
        "cup": "container", "bowl": "container", "plate": "container",
        "bottle": "container", "pot": "container", "basket": "container",
        "drawer": "container", "fridge": "container", "microwave": "appliance",
        "oven": "appliance", "toaster": "appliance", "kettle": "appliance",
        "washing_machine": "appliance", "vacuum": "tool", "broom": "tool",
        "mop": "tool", "cloth": "tool", "sponge": "tool", "iron": "tool",
        "hanger": "tool", "table": "surface", "counter": "surface",
        "bed": "furniture", "sofa": "furniture", "wardrobe": "furniture",
        "bookshelf": "furniture", "curtain": "object", "pillow": "item",
        "towel": "clothing", "shorts": "clothing", "shirt": "clothing",
        "toy": "item", "flower": "item", "key": "item",
    },
    "retail": {
        "shelf": "surface", "shopping_cart": "bin", "checkout_counter": "surface",
        "cash_register": "appliance", "barcode_scanner": "tool",
        "plastic_bag": "storage", "cardboard_box": "bin",
        "snack": "food", "fruit": "food", "frozen_item": "food",
        "price_tag": "item", "metal_detector": "tool", "gong": "tool",
    },
    "industrial": {
        "conveyor_belt": "surface", "material_frame": "container",
        "target_box": "storage", "logistics_box": "bin",
        "air_column_film": "tool", "permanent_magnet": "item",
        "medicine_box": "container", "memory_module": "item",
        "dumbbell": "item", "storage_box_large": "bin",
    },
    "restaurant": {
        "tray": "surface", "serving_plate": "container",
        "teapot": "container", "milk_tea_cup": "container",
        "menu": "document", "cutting_board": "surface",
        "dough": "food", "noodle": "food", "salad": "food",
        "straw": "tool", "knife": "tool", "ladle": "tool",
        "feed_basket": "container",
    },
    "office": {
        "pen": "tool", "pen_holder": "bin", "desk": "surface", "whiteboard": "object",
        "whiteboard_eraser": "tool", "shredder": "appliance",
        "printer": "appliance", "tissue_box": "container",
        "stamp": "tool", "nameplate": "item", "door": "object",
        "door_lock": "object", "reimbursement_form": "document",
        "felt_bag": "storage",
    },
}

# Restricted views. Each definition only applies to well-typed tuples.
ALIASES = {
    "retail": {"on_shelf": "on", "in_cart": "in"},
    "industrial": {"on_belt": "on"},
    "restaurant": {"on_tray": "on"},
    "office": {"on_desk": "on", "in_holder": "in"},
}

PREDICATES = {
    "domestic": dict(
        on="item surface", holding="agent item", reachable="agent object",
        hand_free="agent", clear="surface", graspable="item", blocked="item",
        open="container", closed="container", clean="object", dirty="object",
        folded="clothing", hung="clothing", boiling="container", powered_on="object",
        empty="container", ironed="clothing", plugged_in="appliance", curtain_open="object",
        arranged="object", stacked="item item", used_on_stove="container", **{"in": "item storage"}),
    "retail": dict(on_shelf="item shelf", scanned="item", bagged="item", restocked="shelf",
                   in_cart="item shopping_cart", price_checked="item"),
    "industrial": dict(assembled="item item", calibrated="item", packed="item",
                       on_belt="item conveyor_belt", sorted_into="item target_box",
                       inserted="item item"),
    "restaurant": dict(cooked="food", portioned="food", served="food", on_tray="item tray",
                       sliced="food", stirred="food", kneaded="food"),
    "office": dict(filed="document", stamped="document", shredded="document",
                   printed="document", locked="object", on_desk="item desk",
                   in_holder="tool pen_holder"),
}
GRADED = {
    "domestic": dict(hot=("object", .7), fragile=("object", .5), full=("container", .8),
                     heavy=("item", .7), wet=("object", .5), wrinkled=("clothing", .5)),
    "retail": dict(shelf_load=("surface", .9)),
    "industrial": dict(aligned=("item item", .8)),
    "restaurant": dict(temperature=("food", .5), seasoned=("food", .5)),
    "office": dict(confidential=("document", .5)),
}


def params(spec):
    return [token.split(":") for token in spec.split()]


def literals(spec):
    atoms = []
    for term in spec.split(","):
        name, *args = term.split()
        atoms.append(Predicate(name.removeprefix("!"), args, name.startswith("!")))
    return atoms


def action(name, signature, pre, eff):
    return ActionTemplate(name, [TypedParam(*p) for p in params(signature)],
                          literals(pre), literals(eff))


def guard(name, actions, conditions):
    return Constraint(name, actions.split(), literals(conditions))


def query(name, signature, body, op="all"):
    return dict(name=name, params=params(signature), op=op,
                body=[p.to_dict() for p in literals(body)])


# All pickup variants consume a concrete source and one free hand.
PICKUPS = "pick grasp lift"
TAKE = ("x:item src:surface a:agent", "on x src, reachable a x, graspable x, hand_free a",
        "holding a x, !on x src, !hand_free a")
RELEASE = "!holding a x, hand_free a"
ACTIONS = {
    "domestic": [
        *(action(n, *TAKE) for n in PICKUPS.split()),
        action("place", "x:item dst:surface a:agent", "holding a x", "on x dst, " + RELEASE),
        action("pour", "src:bottle dst:cup a:agent",
               "holding a src, !empty src, empty dst, !full dst",
               "empty src, !full src, !empty dst, full dst"),
        action("open", "x:container a:agent", "reachable a x, closed x", "open x, !closed x"),
        action("close", "x:container a:agent", "reachable a x, open x", "closed x, !open x"),
        action("wipe", "s:surface t:sponge a:agent", "holding a t, dirty s", "clean s, !dirty s"),
        action("handover", "x:item a:agent b:agent", "holding a x, hand_free b",
               "holding b x, reachable b x, !hand_free b, " + RELEASE),
        *(action(n, "x:item a:agent", "holding a x", RELEASE) for n in ("release", "drop")),
        action("press_button", "x:appliance a:agent", "reachable a x", "powered_on x"),
        action("insert", "x:item dst:bin a:agent", "holding a x", "in x dst, " + RELEASE),
        action("fold", "x:clothing a:agent", "reachable a x", "folded x"),
        action("hang", "x:clothing h:hook a:agent", "holding a x", "hung x, " + RELEASE),
        action("sweep", "s:surface t:broom a:agent", "holding a t", "clean s, !dirty s"),
        action("iron", "x:clothing t:iron a:agent", "holding a t, powered_on t", "ironed x, !wrinkled x"),
        action("vacuum", "s:surface t:vacuum a:agent", "holding a t, powered_on t", "clean s, !dirty s"),
        action("mop", "s:surface t:mop a:agent", "holding a t", "clean s, !dirty s"),
        action("brush", "x:item t:tool a:agent", "holding a t, dirty x", "clean x, !dirty x"),
    ],
    "retail": [
        action("scan", "x:item t:barcode_scanner a:agent", "holding a t", "scanned x"),
        action("bag", "x:item b:plastic_bag a:agent", "holding a x", "bagged x, in x b, " + RELEASE),
        action("restock", "x:item dst:shelf a:agent", "holding a x",
               "on_shelf x dst, restocked dst, " + RELEASE),
    ],
    "industrial": [
        action("assemble", "x:item y:item a:agent", "holding a x", "assembled x y"),
        action("pack", "x:item b:target_box a:agent", "holding a x",
               "packed x, sorted_into x b, in x b, " + RELEASE),
        action("lift_heavy", *TAKE),
    ],
    "restaurant": [
        *(action(n, "x:food t:knife a:agent", "holding a t", "sliced x") for n in ("chop", "cut")),
        action("serve", "x:food dst:tray a:agent", "on_tray x dst", "served x"),
        action("knead", "x:food a:agent", "reachable a x", "kneaded x"),
        action("hand_out", "x:item a:agent", "holding a x", RELEASE),
    ],
    "office": [
        action("stamp_doc", "x:document t:stamp a:agent", "holding a t", "stamped x"),
        action("shred", "x:document t:shredder a:agent", "reachable a t, powered_on t", "shredded x"),
        action("print_doc", "x:document t:printer a:agent", "reachable a t, powered_on t", "printed x"),
        action("file", "x:document b:felt_bag a:agent", "holding a x", "filed x, in x b, " + RELEASE),
        action("turn_key", "k:key lock:door_lock a:agent", "holding a k", "!locked lock"),
    ],
}

# This benchmark has one hand per agent and no protective equipment.
GUARDS = {
    "domestic": [
        guard("safe_pickup", PICKUPS, "!hot x, !blocked x, !heavy x, !fragile x"),
        guard("full_no_rotate", "pour", "!full src"),
    ],
    "retail": [
        guard("shelf_weight", "place restock", "!shelf_load dst"),
        guard("scan_before_bag", "bag", "scanned x"),
    ],
    "industrial": [
        guard("calibrate_before_assemble", "assemble", "calibrated x"),
        guard("single_hand_limit", "lift_heavy", "!hot x, !blocked x, !heavy x, !fragile x"),
    ],
    "restaurant": [
        guard("hot_safety", "knead", "!hot x"),
        guard("cook_before_serve", "serve", "cooked x"),
    ],
    "office": [
        guard("confidential_no_file", "file", "!confidential x"),
        guard("file_order", "file", "stamped x"),
    ],
}
# Read-only queries have explicit parameters. No implicit existential variables.
RULES = {
    "domestic": [
        query("graspable_derived", "a:agent x:item", "reachable a x, !blocked x"),
        query("safe_to_touch", "x:item", "!hot x"),
        query("laundry_ready", "x:clothing", "dirty x"),
        query("cookware_hot_after_use", "x:container", "used_on_stove x, hot x"),
    ],
    "retail": [
        query("checkout_ready", "x:item", "scanned x, bagged x"),
        query("restock_needed", "s:shelf", "!restocked s, clear s"),
    ],
    "industrial": [
        query("assembly_ready", "x:item y:item", "calibrated x, !assembled x y"),
        query("logistics_complete", "x:item b:conveyor_belt", "packed x, on_belt x b"),
    ],
    "restaurant": [
        query("dish_ready", "x:food", "cooked x, portioned x"),
        query("order_complete", "x:food", "served x"),
    ],
    "office": [
        query("doc_processed", "x:document", "stamped x, filed x"),
        query("room_secured", "d:door_lock l:appliance", "locked d, !powered_on l"),
    ],
}


def build_domain_delta(domain):
    sig = SemanticSignature()
    if domain == "domestic":
        sig.S_t.update(TYPE_HIERARCHY)
        sig.E_t = {"can-grasp", "will-spill", "collision-risk", "goal-progress",
                   "clean-result", "fold-result", "cook-result"}
    sig.S_t.update(DOMAIN_TYPES[domain])
    sig.R_b = {n: BoolPredicate(n, len(t.split()), t.split()) for n, t in PREDICATES[domain].items()}
    sig.R_g = {n: GradedPredicate(n, len(t.split()), t.split(), threshold)
               for n, (t, threshold) in GRADED[domain].items()}
    sig.A_t = {a.name: a for a in ACTIONS[domain]}
    sig.C_t = {c.name: c for c in GUARDS[domain]}
    sig.rules = RULES[domain]
    sig.aliases = ALIASES.get(domain, {})
    return SemanticSignature.from_dict(json.loads(sig.to_json()))


def build_domestic_sigma():
    return build_domain_delta("domestic")


def main():
    from src.core.validation import check_signature
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    current = SemanticSignature()
    for domain in DOMAIN_TYPES:
        delta = build_domain_delta(domain)
        current = current.merge(delta)
        check_signature(current)
        suffix = "" if domain == "domestic" else "_delta"
        delta.save(OUT_DIR / f"{domain}{suffix}.json")
        print(domain, current.stats())


if __name__ == "__main__":
    main()
