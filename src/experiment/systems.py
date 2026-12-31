"""
v2 模型和人工构造的回归任务。
每个模板最多返回一次，场景名称沿用旧版以便追溯。
"""

from __future__ import annotations
import copy
from pathlib import Path
from typing import Dict, List, Optional

from src.core import SemanticSignature, Predicate
from src.rewrite.engine import run_global_rewrite

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
SIGNATURES_DIR = DATA_DIR / "signatures"

DOMAINS = ["domestic", "retail", "industrial", "restaurant", "office"]
DELTA_DOMAINS = DOMAINS[1:]  # 不含 domestic（它是 base）


def load_sigma_0() -> SemanticSignature:
    return SemanticSignature.load(str(SIGNATURES_DIR / "domestic.json"))


def load_deltas() -> List[SemanticSignature]:
    return [SemanticSignature.load(str(SIGNATURES_DIR / f"{d}_delta.json"))
            for d in DELTA_DOMAINS]


class ExperimentSystem:
    """实验系统基类。"""
    name: str

    def setup(self, stage: int, sigma_0: SemanticSignature,
              deltas: List[SemanticSignature], task: Optional[Dict] = None) -> SemanticSignature:
        raise NotImplementedError


class Baseline(ExperimentSystem):
    """Baseline: 始终使用初始 Sigma_0，不扩展。"""
    name = "Baseline"

    def setup(self, stage, sigma_0, deltas, task=None):
        return copy.deepcopy(sigma_0)


class ExpandOnly(ExperimentSystem):
    """Expand-Only: 逐步合并 delta，不做 rewrite。"""
    name = "Expand-Only"

    def setup(self, stage, sigma_0, deltas, task=None):
        current = copy.deepcopy(sigma_0)
        for i in range(min(stage, len(deltas))):
            current = current.merge(deltas[i])
        return current


class ExpandRewrite(ExperimentSystem):
    """Expand+Rewrite: 合并 delta 后全局 rewrite (Pass 1+2)。
    Pass 3 暂停，保留完整约束。"""
    name = "Expand+Rewrite"

    def setup(self, stage, sigma_0, deltas, task=None):
        source = ExpandOnly().setup(stage, sigma_0, deltas)
        return run_global_rewrite(source)[0]


# The old ManualOpt files request unguarded merges and destructive rule deletion.
# They remain historical input only. Compare the two semantics-preserving paths.
ALL_SYSTEMS = [Baseline(), ExpandOnly(), ExpandRewrite()]


# ── 采样任务生成 ──
# 每领域生成可规划的测试任务

def generate_domain_tasks(domain: str, n: Optional[int] = None) -> List[Dict]:
    """每个领域最多返回 n 个不同的模板。"""
    tasks = []

    TASK_TEMPLATES = {
        "domestic": [
            ("pick_cup", {"cup_1": "cup", "table_1": "surface", "robot": "agent"},
             [("on", ["cup_1", "table_1"]), ("reachable", ["robot", "cup_1"]), ("graspable", ["cup_1"])],
             [("holding", ["robot", "cup_1"])]),
            ("place_bowl", {"bowl_1": "bowl", "counter_1": "surface", "robot": "agent"},
             [("holding", ["robot", "bowl_1"])],
             [("on", ["bowl_1", "counter_1"])]),
            ("open_fridge", {"fridge_1": "fridge", "robot": "agent"},
             [("reachable", ["robot", "fridge_1"]), ("closed", ["fridge_1"])],
             [("open", ["fridge_1"])]),
            ("wipe_table", {"table_1": "surface", "sponge_1": "sponge", "robot": "agent"},
             [("holding", ["robot", "sponge_1"]), ("dirty", ["table_1"])],
             [("clean", ["table_1"])]),
            ("fold_shirt", {"shirt_1": "shirt", "robot": "agent"},
             [("reachable", ["robot", "shirt_1"])],
             [("folded", ["shirt_1"])]),
            ("close_drawer", {"drawer_1": "drawer", "robot": "agent"},
             [("reachable", ["robot", "drawer_1"]), ("open", ["drawer_1"])],
             [("closed", ["drawer_1"])]),
            ("hang_towel", {"towel_1": "towel", "hook_1": "hook", "robot": "agent"},
             [("holding", ["robot", "towel_1"])],
             [("hung", ["towel_1"])]),
            ("sweep_floor", {"floor_1": "surface", "broom_1": "broom", "robot": "agent"},
             [("holding", ["robot", "broom_1"])],
             [("clean", ["floor_1"])]),
            ("press_microwave", {"microwave_1": "microwave", "robot": "agent"},
             [("reachable", ["robot", "microwave_1"])],
             [("powered_on", ["microwave_1"])]),
            ("pick_place_bottle", {"bottle_1": "bottle", "table_1": "surface", "counter_1": "surface", "robot": "agent"},
             [("on", ["bottle_1", "table_1"]), ("reachable", ["robot", "bottle_1"]), ("graspable", ["bottle_1"])],
             [("on", ["bottle_1", "counter_1"])]),
        ],
        "retail": [
            ("scan_item", {"snack_1": "snack", "scanner_1": "barcode_scanner", "robot": "agent"},
             [("holding", ["robot", "scanner_1"])],
             [("scanned", ["snack_1"])]),
            ("bag_fruit", {"fruit_1": "fruit", "bag_1": "plastic_bag", "robot": "agent"},
             [("holding", ["robot", "fruit_1"]), ("scanned", ["fruit_1"])],
             [("bagged", ["fruit_1"])]),
            ("restock_shelf", {"snack_1": "snack", "shelf_1": "shelf", "robot": "agent"},
             [("holding", ["robot", "snack_1"])],
             [("on_shelf", ["snack_1", "shelf_1"])]),
        ],
        "industrial": [
            ("pack_box", {"module_1": "memory_module", "box_1": "target_box", "robot": "agent"},
             [("holding", ["robot", "module_1"])],
             [("packed", ["module_1"])]),
            ("lift_dumbbell", {"dumbbell_1": "dumbbell", "floor_1": "surface", "robot": "agent"},
             [("on", ["dumbbell_1", "floor_1"]), ("graspable", ["dumbbell_1"]),
              ("reachable", ["robot", "dumbbell_1"])],
             [("holding", ["robot", "dumbbell_1"])]),
        ],
        "restaurant": [
            ("chop_food", {"salad_1": "salad", "knife_1": "knife", "robot": "agent"},
             [("holding", ["robot", "knife_1"])],
             [("sliced", ["salad_1"])]),
            ("knead_dough", {"dough_1": "dough", "robot": "agent"},
             [("reachable", ["robot", "dough_1"])],
             [("kneaded", ["dough_1"])]),
            ("serve_food", {"noodle_1": "noodle", "tray_1": "tray", "robot": "agent"},
             [("on_tray", ["noodle_1", "tray_1"]), ("cooked", ["noodle_1"])],
             [("served", ["noodle_1"])]),
        ],
        "office": [
            ("stamp_form", {"form_1": "reimbursement_form", "stamp_1": "stamp", "robot": "agent"},
             [("holding", ["robot", "stamp_1"])],
             [("stamped", ["form_1"])]),
            ("shred_doc", {"form_1": "reimbursement_form", "shredder_1": "shredder", "robot": "agent"},
             [("reachable", ["robot", "shredder_1"]), ("powered_on", ["shredder_1"])],
             [("shredded", ["form_1"])]),
            ("print_doc", {"form_1": "reimbursement_form", "printer_1": "printer", "robot": "agent"},
             [("reachable", ["robot", "printer_1"]), ("powered_on", ["printer_1"])],
             [("printed", ["form_1"])]),
        ],
    }

    templates = TASK_TEMPLATES[domain]

    for name_base, objects, init_raw, goal_raw in templates[:n]:
        task = {
            "name": name_base,
            "domain": domain,
            "expected_status": "verified",
            "objects": dict(objects),
            "init": [Predicate(n, list(a)) for n, a in init_raw],
            "goal": [Predicate(n, list(a)) for n, a in goal_raw],
        }
        tasks.append(task)

    return tasks


# v2 regression corpus. A/B/C are legacy identifiers for traceability.
# Serve fixtures explicitly supply cooked food. Seven have no tray and must fail.
CROSS_DOMAIN_TEMPLATES = [
    ("xd_serve_salad",
     {"salad_1": "salad", "counter_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["salad_1", "counter_1"]), ("reachable", ["robot", "salad_1"]),
      ("graspable", ["salad_1"]), ("cooked", ["salad_1"])],
     [("served", ["salad_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_serve_fruit",
     {"fruit_1": "fruit", "shelf_1": "shelf", "tray_1": "tray", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("reachable", ["robot", "fruit_1"]),
      ("graspable", ["fruit_1"]), ("cooked", ["fruit_1"])],
     [("served", ["fruit_1"])],
     "A", ["retail", "restaurant"]),

    ("xd_serve_noodle",
     {"noodle_1": "noodle", "table_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["noodle_1", "table_1"]), ("reachable", ["robot", "noodle_1"]),
      ("graspable", ["noodle_1"]), ("cooked", ["noodle_1"])],
     [("served", ["noodle_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_serve_dough",
     {"dough_1": "dough", "counter_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["dough_1", "counter_1"]), ("reachable", ["robot", "dough_1"]),
      ("graspable", ["dough_1"]), ("cooked", ["dough_1"])],
     [("served", ["dough_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_pen_to_desk",
     {"pen_1": "pen", "table_1": "surface", "desk_1": "desk", "robot": "agent"},
     [("on", ["pen_1", "table_1"]), ("reachable", ["robot", "pen_1"]),
      ("graspable", ["pen_1"])],
     [("on_desk", ["pen_1", "desk_1"])],
     "A", ["domestic", "office"]),

    ("xd_form_to_desk",
     {"form_1": "reimbursement_form", "shelf_1": "shelf", "desk_1": "desk", "robot": "agent"},
     [("on_shelf", ["form_1", "shelf_1"]), ("reachable", ["robot", "form_1"]),
      ("graspable", ["form_1"])],
     [("on_desk", ["form_1", "desk_1"])],
     "A", ["retail", "office"]),

    ("xd_module_to_desk",
     {"module_1": "memory_module", "belt_1": "conveyor_belt", "desk_1": "desk", "robot": "agent"},
     [("on_belt", ["module_1", "belt_1"]), ("reachable", ["robot", "module_1"]),
      ("graspable", ["module_1"])],
     [("on_desk", ["module_1", "desk_1"])],
     "A", ["industrial", "office"]),

    ("xd_item_to_belt",
     {"bottle_1": "bottle", "table_1": "surface", "belt_1": "conveyor_belt", "robot": "agent"},
     [("on", ["bottle_1", "table_1"]), ("reachable", ["robot", "bottle_1"]),
      ("graspable", ["bottle_1"])],
     [("on_belt", ["bottle_1", "belt_1"])],
     "A", ["domestic", "industrial"]),

    ("xd_snack_to_belt",
     {"snack_1": "snack", "shelf_1": "shelf", "belt_1": "conveyor_belt", "robot": "agent"},
     [("on_shelf", ["snack_1", "shelf_1"]), ("reachable", ["robot", "snack_1"]),
      ("graspable", ["snack_1"])],
     [("on_belt", ["snack_1", "belt_1"])],
     "A", ["retail", "industrial"]),

    ("xd_cup_to_tray",
     {"cup_1": "cup", "table_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["cup_1", "table_1"]), ("reachable", ["robot", "cup_1"]),
      ("graspable", ["cup_1"])],
     [("on_tray", ["cup_1", "tray_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_fruit_to_tray",
     {"fruit_1": "fruit", "shelf_1": "shelf", "tray_1": "tray", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("reachable", ["robot", "fruit_1"]),
      ("graspable", ["fruit_1"])],
     [("on_tray", ["fruit_1", "tray_1"])],
     "A", ["retail", "restaurant"]),


    ("xd_serve_crowded",  # 6 objects, serve-chain + extra distractors
     {"salad_1": "salad", "bowl_1": "bowl", "cup_1": "cup",
      "counter_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["salad_1", "counter_1"]), ("on", ["bowl_1", "counter_1"]),
      ("reachable", ["robot", "salad_1"]), ("reachable", ["robot", "bowl_1"]),
      ("graspable", ["salad_1"]), ("graspable", ["bowl_1"]), ("cooked", ["salad_1"])],
     [("served", ["salad_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_desk_crowded",  # 6 objects, on_desk + distractors
     {"pen_1": "pen", "form_1": "reimbursement_form", "stamp_1": "stamp",
      "table_1": "surface", "desk_1": "desk", "robot": "agent"},
     [("on", ["pen_1", "table_1"]), ("on", ["form_1", "table_1"]),
      ("reachable", ["robot", "pen_1"]), ("reachable", ["robot", "form_1"]),
      ("graspable", ["pen_1"]), ("graspable", ["form_1"])],
     [("on_desk", ["pen_1", "desk_1"])],
     "A", ["domestic", "office"]),

    ("xd_lift_to_desk",  # industrial → office, 2 步
     {"dumbbell_1": "dumbbell", "floor_1": "surface", "desk_1": "desk", "robot": "agent"},
     [("on", ["dumbbell_1", "floor_1"]), ("reachable", ["robot", "dumbbell_1"]), ("graspable", ["dumbbell_1"])],
     [("on_desk", ["dumbbell_1", "desk_1"])],
     "A", ["industrial", "office"]),

    ("xd_belt_crowded",  # 5 objects, on_belt + distractor
     {"module_1": "memory_module", "box_1": "target_box",
      "table_1": "surface", "belt_1": "conveyor_belt", "robot": "agent"},
     [("on", ["module_1", "table_1"]), ("reachable", ["robot", "module_1"]),
      ("graspable", ["module_1"])],
     [("on_belt", ["module_1", "belt_1"])],
     "A", ["domestic", "industrial"]),

    ("xd_tray_crowded",  # 5 objects, on_tray + distractor
     {"fruit_1": "fruit", "snack_1": "snack",
      "shelf_1": "shelf", "tray_1": "tray", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("on_shelf", ["snack_1", "shelf_1"]),
      ("reachable", ["robot", "fruit_1"]), ("reachable", ["robot", "snack_1"]),
      ("graspable", ["fruit_1"]), ("graspable", ["snack_1"])],
     [("on_tray", ["fruit_1", "tray_1"])],
     "A", ["retail", "restaurant"]),

    ("xd_fold_to_tray",  # domestic → restaurant, 3 步
     {"shirt_1": "shirt", "table_1": "surface", "tray_1": "tray", "robot": "agent"},
     [("on", ["shirt_1", "table_1"]), ("reachable", ["robot", "shirt_1"]), ("graspable", ["shirt_1"])],
     [("folded", ["shirt_1"]), ("on_tray", ["shirt_1", "tray_1"])],
     "A", ["domestic", "restaurant"]),

    ("xd_triple_chain",
     {"module_1": "memory_module", "counter_1": "surface",
      "tray_1": "tray", "robot": "agent"},
     [("on", ["module_1", "counter_1"]), ("reachable", ["robot", "module_1"]), ("graspable", ["module_1"])],
     [("on_tray", ["module_1", "tray_1"])],
     "A", ["industrial", "domestic", "restaurant"]),

    ("xd_shelf_serve_fruit",
     {"fruit_1": "fruit", "shelf_1": "shelf", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("reachable", ["robot", "fruit_1"]),
      ("graspable", ["fruit_1"]), ("cooked", ["fruit_1"])],
     [("served", ["fruit_1"])],
     "B", ["retail", "restaurant"]),

    ("xd_shelf_serve_snack",
     {"snack_1": "snack", "shelf_1": "shelf", "robot": "agent"},
     [("on_shelf", ["snack_1", "shelf_1"]), ("reachable", ["robot", "snack_1"]),
      ("graspable", ["snack_1"]), ("cooked", ["snack_1"])],
     [("served", ["snack_1"])],
     "B", ["retail", "restaurant"]),

    ("xd_desk_serve_salad",
     {"salad_1": "salad", "desk_1": "desk", "robot": "agent"},
     [("on_desk", ["salad_1", "desk_1"]), ("reachable", ["robot", "salad_1"]),
      ("graspable", ["salad_1"]), ("cooked", ["salad_1"])],
     [("served", ["salad_1"])],
     "B", ["office", "restaurant"]),

    ("xd_desk_serve_dough",
     {"dough_1": "dough", "desk_1": "desk", "robot": "agent"},
     [("on_desk", ["dough_1", "desk_1"]), ("reachable", ["robot", "dough_1"]),
      ("graspable", ["dough_1"]), ("cooked", ["dough_1"])],
     [("served", ["dough_1"])],
     "B", ["office", "restaurant"]),

    ("xd_belt_serve_noodle",
     {"noodle_1": "noodle", "belt_1": "conveyor_belt", "robot": "agent"},
     [("on_belt", ["noodle_1", "belt_1"]), ("reachable", ["robot", "noodle_1"]),
      ("graspable", ["noodle_1"]), ("cooked", ["noodle_1"])],
     [("served", ["noodle_1"])],
     "B", ["industrial", "restaurant"]),

    ("xd_belt_serve_fruit",
     {"fruit_1": "fruit", "belt_1": "conveyor_belt", "robot": "agent"},
     [("on_belt", ["fruit_1", "belt_1"]), ("reachable", ["robot", "fruit_1"]),
      ("graspable", ["fruit_1"]), ("cooked", ["fruit_1"])],
     [("served", ["fruit_1"])],
     "B", ["industrial", "restaurant", "retail"]),

    ("xd_shelf_serve_crowded",
     {"fruit_1": "fruit", "snack_1": "snack", "shelf_1": "shelf", "tray_1": "tray", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("on_shelf", ["snack_1", "shelf_1"]),
      ("reachable", ["robot", "fruit_1"]), ("reachable", ["robot", "snack_1"]),
      ("graspable", ["fruit_1"]), ("graspable", ["snack_1"]), ("cooked", ["fruit_1"])],
     [("served", ["fruit_1"])],
     "C", ["retail", "restaurant"]),

    ("xd_desk_serve_crowded",
     {"salad_1": "salad", "dough_1": "dough", "desk_1": "desk", "robot": "agent"},
     [("on_desk", ["salad_1", "desk_1"]), ("on_desk", ["dough_1", "desk_1"]),
      ("reachable", ["robot", "salad_1"]), ("reachable", ["robot", "dough_1"]),
      ("graspable", ["salad_1"]), ("graspable", ["dough_1"]), ("cooked", ["salad_1"])],
     [("served", ["salad_1"])],
     "C", ["office", "restaurant"]),

    ("xd_shelf_to_desk_crowded",
     {"form_1": "reimbursement_form", "note_1": "reimbursement_form", "shelf_1": "shelf", "desk_1": "desk", "robot": "agent"},
     [("on_shelf", ["form_1", "shelf_1"]), ("on_shelf", ["note_1", "shelf_1"]),
      ("reachable", ["robot", "form_1"]), ("reachable", ["robot", "note_1"]),
      ("graspable", ["form_1"]), ("graspable", ["note_1"])],
     [("on_desk", ["form_1", "desk_1"])],
     "C", ["retail", "office"]),

    ("xd_belt_to_desk_crowded",
     {"module_1": "memory_module", "part_1": "memory_module", "belt_1": "conveyor_belt", "desk_1": "desk", "robot": "agent"},
     [("on_belt", ["module_1", "belt_1"]), ("on_belt", ["part_1", "belt_1"]),
      ("reachable", ["robot", "module_1"]), ("reachable", ["robot", "part_1"]),
      ("graspable", ["module_1"]), ("graspable", ["part_1"])],
     [("on_desk", ["module_1", "desk_1"])],
     "C", ["industrial", "office"]),

    ("xd_shelf_to_tray_crowded",
     {"fruit_1": "fruit", "snack_1": "snack", "shelf_1": "shelf", "tray_1": "tray", "robot": "agent"},
     [("on_shelf", ["fruit_1", "shelf_1"]), ("on_shelf", ["snack_1", "shelf_1"]),
      ("reachable", ["robot", "fruit_1"]), ("reachable", ["robot", "snack_1"]),
      ("graspable", ["fruit_1"]), ("graspable", ["snack_1"])],
     [("on_tray", ["fruit_1", "tray_1"])],
     "C", ["retail", "restaurant"]),

    ("xd_belt_to_tray_crowded",
     {"module_1": "memory_module", "part_1": "memory_module", "belt_1": "conveyor_belt", "tray_1": "tray", "robot": "agent"},
     [("on_belt", ["module_1", "belt_1"]), ("on_belt", ["part_1", "belt_1"]),
      ("reachable", ["robot", "module_1"]), ("reachable", ["robot", "part_1"]),
      ("graspable", ["module_1"]), ("graspable", ["part_1"])],
     [("on_tray", ["module_1", "tray_1"])],
     "C", ["industrial", "restaurant"]),
]


NO_TRAY = frozenset({
    "xd_shelf_serve_fruit", "xd_shelf_serve_snack", "xd_desk_serve_salad",
    "xd_desk_serve_dough", "xd_belt_serve_noodle", "xd_belt_serve_fruit",
    "xd_desk_serve_crowded",
})


def generate_cross_domain_tasks(n: Optional[int] = None) -> List[Dict]:
    """生成跨域组合任务；默认返回全部模板各一份。"""
    tasks = []
    templates = CROSS_DOMAIN_TEMPLATES

    for name_base, objects, init_raw, goal_raw, dtype, domains in templates[:n]:
        task = {
            "name": name_base,
            "domain": "cross_domain",
            "objects": dict(objects),
            "init": [Predicate(nm, list(a)) for nm, a in init_raw],
            "goal": [Predicate(nm, list(a)) for nm, a in goal_raw],
            "degrade_type": dtype,
            "expected_status": "unsolvable" if name_base in NO_TRAY else "verified",
            "involved_domains": list(domains),
        }
        tasks.append(task)

    return tasks
