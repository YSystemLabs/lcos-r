#!/usr/bin/env python3
"""Run all P1 checks or one independent measurement."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.experiment.p1 import DEFAULT, RUNS, run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", choices=["all", *RUNS], default="all")
    parser.add_argument("--out", type=Path, default=DEFAULT)
    args = parser.parse_args()
    run(args.part, args.out)
