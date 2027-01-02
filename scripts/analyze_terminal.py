#!/usr/bin/env python3
"""Validate the terminal follow-up independently of the initial trigger cost gates."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.analyze_early import keyed, read
from scripts.analyze_incremental import mid, pair
from scripts.analyze_reach import outcome
from scripts.analyze_reach_switch import check_counts
from scripts.analyze_trigger import check_clock
from src.experiment.p2_audit import require
from src.experiment.terminal_cases import ARMS, BLOCKS, DESIGNS, stream


def analyze(folder):
    print(folder, read(folder, "environment"))
    graphs = keyed(read(folder, "audit"), ["group"])
    for name, n in (("single", 4096), ("moving", 4096), ("cold_single", 4096),
                    ("cold_moving", 4096), ("attachments", 256)):
        graph = graphs.pop((name,))
        check_counts(graph, n)
        if name.startswith("cold_"):
            require(int(graph["omitted"]) > 0 and int(graph["source_omitted"]) > 0, "unused filter")
    keys = ["family", "size", "seed"]
    cases = keyed(read(folder, "trials"), keys)
    times = keyed(read(folder, "times"), keys + ["arm"])
    peaks = keyed(read(folder, "peaks"), keys + ["arm"])
    gates = {}
    for family, size in DESIGNS:
        detail = keyed(read(folder, "steps_" + family), keys + ["step"])
        rows, memory = {a: [] for a in ARMS}, {}
        _, frames = stream(family, size, BLOCKS[0][0])
        for seed, order in BLOCKS:
            key = family, str(size), str(seed)
            trial = cases.pop(key)
            check_counts(trial, 13)
            for slot, arm in enumerate(order):
                ak = key + (arm,)
                r = times.pop(ak)
                rows[arm].append(r)
                require(int(r["slot"]) == slot and r["known"] == "13" and r["positive"] == trial["positive"],
                        "order or coverage")
                check_clock(r)
                if seed == BLOCKS[0][0]:
                    memory[arm] = int(peaks.pop(ak)["peak_bytes"]) / 2**20
                if arm != "auto":
                    require(max(int(r["max_forward"]), int(r["max_source"])) <= 64, "budget")
                if arm == "trigger" and family in ("fan_in", "fan_out"):
                    require(r["stops"] == r["source_stops"] == "13" and r["kept"] == str(975 * 13 + 6),
                            "boundary baseline")
                if arm != "terminal":
                    continue
                items = [detail.pop(key + (str(i),)) for i in range(13)]
                require(abs(float(items[0]["total"]) - float(r["cold"])) < .00002 and
                        abs(sum(float(x["total"]) for x in items[1:]) - 12 * float(r["warm"])) < .00013,
                        "individual request clocks")
                for frame, item in zip(frames, items, strict=True):
                    outcome(frame, item)
                    require(item["proof_status"] == ("support_proved" if frame.length is None
                                                      else "minimum_proved"), "unproved")
                    for side, prefix in (("planner", ""), ("source", "source_")):
                        require(0 <= int(item[prefix + "rows"]) <= int(item[prefix + "forward"]) <= 64,
                                "row charges")
                        require(item[side] in ("rebuild", "delta", "bypass", "backward"), "mode")
                for field in ("kept", "forward", "source_forward"):
                    require(sum(int(o[field]) for o in items) == int(r[field]), ("sum", field))
                for side, field in (("planner", "stops"), ("source", "source_stops")):
                    require(sum(o[side] == "bypass" for o in items) == int(r[field]), "stops")
                if family in ("fan_in", "fan_out"):
                    first = items[0]
                    require(first["kept"] == first["rules"] == "7" and
                            first["planner"] == first["source"] == "rebuild", "initial boundary")
        require(not detail, "extra steps")
        a, b, t = (rows[arm] for arm in ARMS)
        r, wins = pair(t, b)
        warm, _ = pair(t, b, "warm")
        other, _ = pair(t, a)
        if family in ("fan_in", "fan_out"):
            gates[family] = r <= .50 and wins >= 5
        else:
            gates[family] = max(r, warm) <= 1.15
        print(f"{family:9} total {mid(a,'total'):7.3f} {mid(b,'total'):7.3f} {mid(t,'total'):7.3f}"
              f"  T/trigger {r:.5f} ({wins}/6) warm {warm:.5f} T/auto {other:.5f}"
              f"  stops {mid(t,'stops'):.0f}+{mid(t,'source_stops'):.0f}"
              f"  MiB " + " ".join(f"{memory[x]:.3f}" for x in ARMS))
    require(not any((graphs, cases, times, peaks)), "extra rows")
    print(gates)
    return gates


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("provide result directories")
    runs = [analyze(Path(p)) for p in sys.argv[1:]]
    if len(runs) == 2:
        print("both runs", {k: all(r[k] for r in runs) for k in runs[0]})
