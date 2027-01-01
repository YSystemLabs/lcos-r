#!/usr/bin/env python3
"""Run the two P2 follow-up experiments serially."""
import argparse
import os
from pathlib import Path
import platform
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import _write
from src.experiment.p2x import memory, timing
from src.experiment.p2x_audit import audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    env = dict(python=platform.python_version(), system=platform.system(), machine=platform.machine(),
               seed=os.getenv("PYTHONHASHSEED", "random"))
    print(env, flush=True)
    _write(args.out / "environment.csv", [env])
    audit(args.out)
    timing(args.out)
    memory(args.out)
