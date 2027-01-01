#!/usr/bin/env python3
"""Run the pre-specified P2 proof experiments in a new output directory."""
import argparse
import os
import platform
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p2 import OUT, RUNS

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", choices=["all", *RUNS], default="all")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    print(platform.python_version(), platform.system(), "seed", os.getenv("PYTHONHASHSEED"), flush=True)
    for name, run in RUNS.items():
        if args.part in ("all", name):
            print(name, flush=True)
            run(args.out)
