#!/usr/bin/env python3
"""Read-only audit of the primary forward/backward experiment and both cost gates."""
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from src.experiment.p2_audit import require
from src.experiment.reach_cases import ARMS, BLOCKS, FAMILIES, SIZES, guarded, sequence


def outcome(frame, row):
    require(row["label"] == frame.label and row["status"] == frame.expected()["expected_status"]
            and int(row["length"]) == (frame.length or 0), "unexpected result")


def analyze(folder):
    print(folder, read(folder, "environment"))
    prior = {g: int(r["cases"]) for (g,), r in keyed(read(folder, "prior"), ["group"]).items()}
    require(prior == dict(old=71, heldout=32, switch=312, attachments=256, directed=4096), "prior")
    faults = keyed(read(folder, "faults"), ["fault"])
    require({k[0]: (r["veto"], r["steps"], r["after"]) for k, r in faults.items()} == {
        "drop_forward_seed": ("false_negative", "7", "snapshot"),
        "drop_backward_shortcut": ("nonminimal", "2", "snapshot")}, "faults")
    recovery = keyed(read(folder, "recovery"), ["seed"])
    for seed, _ in BLOCKS:
        r = recovery[str(seed),]
        require((r["accepted"], r["rejected"], r["rebuilds"]) == ("4", "3", "3"), "recovery")
    require(len(recovery) == len(BLOCKS), "recovery rows")
    print("recovery ms", round(mid(recovery.values(), "total"), 3))
    guard = keyed(read(folder, "guarded"), ["arm", "step"])
    for arm in ARMS:
        for i, frame in enumerate(guarded()[1]):
            outcome(frame, guard.pop((arm, str(i))))
    keys = ["family", "size", "seed"]
    records = keyed(read(folder, "trials"), keys)
    require(records.pop(("guarded", "3", str(BLOCKS[0][0])))["cases"] == "6", "dynamic guard")
    times = keyed(read(folder, "times"), keys + ["arm"])
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    gates = {}
    for f in FAMILIES:
        detail = keyed(read(folder, f), keys + ["arm", "step"])
        for n in SIZES:
            rows = {arm: [] for arm in ARMS}
            memory = {}
            for seed, order in BLOCKS:
                key = f, str(n), str(seed)
                audit = records.pop(key)
                require(int(audit["positive"]) + int(audit["negative"]) == int(audit["cases"]) == 13,
                        "audit cases")
                if n == 1000:
                    _, frames = sequence(f, n, seed)
                for slot, arm in enumerate(order):
                    ak = key + (arm,)
                    r = times.pop(ak)
                    require(int(r["slot"]) == slot and r["known"] == "13" and float(r["total"]) > 0,
                            "coverage or order")
                    require(abs(float(r["cold"]) + 12 * float(r["warm"]) - float(r["total"])) < 0.1,
                            "inconsistent timing")
                    rows[arm].append(r)
                    if seed == BLOCKS[0][0]:
                        memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                    if n != 1000:
                        continue
                    items = [detail.pop(ak + (str(i),)) for i in range(13)]
                    for frame, item in zip(frames, items, strict=True):
                        outcome(frame, item)
                        if arm != "backward":
                            require(item["facts"] == item["source_facts"] and
                                    all(item[x] in ("delta", "rebuild") for x in ("planner", "source")),
                                    "saturation discrepancy")
                    for k in ("forward", "source_forward", "generated", "kept", "bindings", "build", "proof"):
                        require(sum(int(o[k]) for o in items) == int(r[k]), ("totals", k))
                    if arm != "backward":
                        require(sum(int(o["source_rules"]) for o in items) == int(audit["rules"]) and
                                r["kept"] == audit["moves"], "offline rules or moves")
                    if f == "dormant":
                        a = items[1]
                        size = "998" if arm == "backward" else "7"
                        require((a["kept"], a["source_rules"]) == (size, size) and
                                r["attach"] == a["total"], "boundary")
                for k in ("generated", "kept", "bindings", "proof"):
                    require(rows["rebuild"][-1][k] == rows["delta"][-1][k], ("maintenance error", k))
            print(f"{f} {n}")
            for arm in ARMS:
                a = rows[arm]
                print(f"  {arm:8} total {mid(a,'total'):.3f}  first edit {mid(a,'attach'):.4f}"
                      f"  peak {memory[arm]:.3f}  fwd {mid(a,'forward'):.0f}+{mid(a,'source_forward'):.0f}")
            for ref, limit in (("backward", 0.50), ("rebuild", 0.90)):
                ratio, wins = pair(rows["delta"], rows[ref])
                print(f"  delta/{ref} {ratio:.5f} ({wins}/6)")
                if f == "dormant" and n == 1000:
                    gates[ref] = ratio <= limit and wins >= 5
        require(not detail, "surplus detail")
    require(not any((records, guard, times, peaks)), "surplus rows")
    print("primary gates", gates)
    return gates


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(p)) for p in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {k: all(r[k] for r in runs) for k in runs[0]})
