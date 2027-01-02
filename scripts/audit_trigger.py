#!/usr/bin/env python3
"""Independent, untimed checks for the trigger experiment."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.run_reach_switch import audit
from src.experiment.p1 import _write
from src.experiment.trigger_audit import exact, faults, sweep, trials

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    out = p.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for name, stream in (("faults", faults()), ("grid", sweep()), ("prior", audit("trigger", cap=64)),
                         ("full", exact()), ("trials", trials())):
        data = list(stream)
        _write(out / f"{name}.csv", data)
        print(name, sum(r.get("cases", 1) for r in data), flush=True)
