#!/usr/bin/env python3
"""Check paired coverage, per-side work limits, fallback and time gates."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_reach import outcome
from scripts.analyze_reach_switch import check_counts
from src.experiment.p2_audit import require
from src.experiment.reach_budget_cases import ARMS, BLOCKS, DESIGNS, PROPAGATION_CAP, inputs


def analyze(folder):
    print(folder, read(folder, "environment"))
    prior = keyed(read(folder, "prior"), ["group"])
    for name, n in dict(old=71, heldout=32, switch=312, attachments=256, directed=4096, guarded=6).items():
        check_counts(prior.pop((name,)), n)
    keys = ["family", "size", "seed"]
    times = keyed(read(folder, "times"), keys + ["arm"])
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    detail = keyed(read(folder, "pins") + read(folder, "other"), keys + ["step"])
    gates = {}
    for family, size in DESIGNS:
        rows, memory = {a: [] for a in ARMS}, {}
        # Only identifiers and the order of declarations depend on the seed.
        _, frames = inputs(family, size, BLOCKS[0][0])
        for seed, order in BLOCKS:
            key = family, str(size), str(seed)
            for slot, arm in enumerate(order):
                ak = key + (arm,)
                row = times.pop(ak)
                require(int(row["slot"]) == slot and row["known"] == "13" and float(row["total"]) > 0,
                        "order or coverage")
                require(abs(float(row["cold"]) + 12 * float(row["warm"]) - float(row["total"])) < .1,
                        "clock")
                rows[arm].append(row)
                if seed == BLOCKS[0][0]:
                    memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                if family.startswith("pins") and arm == "backward":
                    require(row["edit_kept"] == row["edit_rules"] == family[4:], "count before probe")
                if arm != "bounded":
                    require(row["planner_abort"] == row["source_abort"] == "0", "baseline cutoff")
                    continue
                items = [detail.pop(key + (str(i),)) for i in range(13)]
                for r, frame in zip(items, frames, strict=True):
                    outcome(frame, r)
                for side, checks in (("planner", "forward"), ("source", "source_forward")):
                    counts = [int(item[checks]) for item in items]
                    require(0 <= min(counts) and max(counts) == int(row["peak_" + side])
                            <= PROPAGATION_CAP and sum(counts) == int(row[checks]), "cap accounting")
                    modes = [item[side] for item in items]
                    require(set(modes) <= {"backward", "delta", "rebuild", "bypass"} and
                            modes.count("bypass") == int(row[side + "_abort"]), "aborted work")
                    for item in items:
                        if item[side] == "bypass":
                            require(int(item[checks]) == PROPAGATION_CAP, "unexpected cutoff")
                require(items[1]["kept"] == row["edit_kept"] and items[1]["source_rules"] == row["edit_rules"]
                        and sum(int(item["kept"]) for item in items) == int(row["kept"]), "detail")
                if family == "dormant":
                    require(row["edit_kept"] == row["edit_rules"] == "7", "boundary")
                if family.startswith("pins"):
                    require(all(o["kept"] == o["source_rules"] == family[4:] for o in items),
                            "partial filter leaked through fallback")
        trial = rows["bounded"]
        b, wins = pair(trial, rows["backward"])
        a, saved = pair(trial, rows["auto"])
        print(f"{family} {size}  B/A/C ms {', '.join(format(mid(rows[x],'total'),'.3f') for x in ARMS)}"
              f"  C/B {b:.5f} ({wins}/6)  C/A {a:.5f} ({saved}/6)"
              f"  abort {mid(trial,'planner_abort'):.0f}+{mid(trial,'source_abort'):.0f}")
        for x in ARMS:
            r = rows[x]
            print(f" {x:8} peak {memory[x]:.3f} MiB  work {mid(r,'forward'):.0f}+{mid(r,'source_forward'):.0f}"
                  f"  edit {mid(r,'edit_kept'):.0f}/{mid(r,'edit_rules'):.0f}  warm {mid(r,'warm'):.3f}")
        if family == "pins16":
            gates[family] = b <= 1.10
        elif family == "pins17":
            gates[f"improved-{size}"] = a <= .50 and saved >= 5
            gates[f"near-{size}"] = b <= 1.50
        elif family == "dormant":
            gates[family] = b <= .50 and wins >= 5
    require(not any((prior, times, peaks, detail)), "extra rows")
    print(gates)
    return gates


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(p)) for p in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {k: all(r[k] for r in runs) for k in runs[0]})
