"""Generate a synthetic regression fixture (~23 MB), never customer data."""

import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
args = parser.parse_args()
with args.output.open("x", encoding="utf-8", newline="") as f:
    f.write("id,amount,code,remarks\n")
    for i in range(10_000):
        extra = "," + "x" * 1500 if i % 2 == 0 else ""
        f.write(f"{i},{i % 997}.50,C{i}," + "x" * 1500 + extra + "\n")
