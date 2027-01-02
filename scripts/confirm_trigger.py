#!/usr/bin/env python3
"""Archive or inspect the paired timing rerun after the composite-key correction."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_trigger import analyze, check_clock
from src.experiment.p1 import _write
from src.experiment.p2_audit import require
from src.experiment.trigger_cases import ARMS, DESIGNS, blocks


def archive(folder, destination):
    analyze(folder)  # check against this rerun's complete independent audit before reducing
    fields = ("family", "size", "seed", "slot", "arm", "total", "cold", "warm", "known",
              "max_warm_trigger_reviewed", "max_warm_source_trigger_reviewed", "edit_kept", "edit_rules",
              "stops", "source_stops")
    rows = [{k: r[k] for k in fields} for name, _ in DESIGNS for r in read(folder, "times_" + name)]
    _write(destination, rows)


def inspect(path):
    print(path)
    rows = keyed(read(path.parent, path.stem), ["family", "size", "seed", "arm"])
    for f, n in DESIGNS:
        groups = {arm: [] for arm in ARMS}
        for seed, order in blocks():
            for slot, arm in enumerate(order):
                r = rows.pop((f, str(n), str(seed), arm))
                require(int(r["slot"]) == slot and r["known"] == "13", "position or coverage")
                check_clock(r)
                if arm == "trigger":
                    if f == "many":
                        require(r["edit_kept"] == r["edit_rules"] == "7" and
                                r["stops"] == r["source_stops"] == "0", "boundary changed")
                    if f in ("pulse", "isolated"):
                        require(max(int(r["max_warm_trigger_reviewed"]),
                                    int(r["max_warm_source_trigger_reviewed"])) <= 2, "review scope")
                groups[arm].append(r)
        t = groups["trigger"]
        print(f"{f:9s} total {mid(t, 'total'):.3f} warm {mid(t, 'warm'):.4f}")
        for arm in ("bounded", "auto", "rescan"):
            b, w = pair(t, groups[arm])
            h, v = pair(t, groups[arm], "warm")
            print(f"  vs {arm:7s} {b:.5f} ({w}/10) warm {h:.5f} ({v}/10)")
    require(not rows, "extra confirmation rows")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, nargs="+")
    p.add_argument("--archive-from", type=Path)
    args = p.parse_args()
    if args.archive_from:
        if len(args.file) != 1:
            p.error("--archive-from takes one output file")
        archive(args.archive_from, args.file[0])
    for path in args.file:
        inspect(path)
