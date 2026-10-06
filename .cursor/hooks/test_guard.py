#!/usr/bin/env python3
"""Run every case in guard-cases.tsv through guard_shell.decide and report mismatches."""
import os
import sys

os.environ["HOME"] = "/home/box"  # fixed so ~ and $HOME cases are deterministic
sys.path.insert(0, os.path.dirname(__file__))
from guard_shell import decide  # noqa: E402

path = os.path.join(os.path.dirname(__file__), "guard-cases.tsv")
fails = total = 0
for line in open(path, encoding="utf-8"):
    if not line.strip() or line.startswith("#"):
        continue
    parts = line.rstrip("\n").split("\t")
    expected, cmd = parts[0], parts[1]
    cwd = parts[2] if len(parts) > 2 else "/tmp"
    got = decide(cmd, cwd)["permission"]
    total += 1
    if got != expected:
        fails += 1
        print(f"FAIL expected {expected}, got {got}: {cmd}")
print(f"hooks-test: {total - fails}/{total} cases match")
sys.exit(1 if fails else 0)
