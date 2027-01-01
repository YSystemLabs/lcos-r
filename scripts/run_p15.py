#!/usr/bin/env python3
"""Reproduce the frozen P1.5 experiments."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p15 import OUT, RUNS, run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", choices=["all", *RUNS], default="all")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    run(args.part, args.out)
