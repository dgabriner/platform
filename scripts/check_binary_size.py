#!/usr/bin/env python3
"""Fail when a tracked binary file is too big (docs/specs/finite-parse.md, "Binary size gate").

Rules, on files from ``git ls-files`` with sizes read from the working tree:

  binary      a binary file (a NUL byte in its first 8 KiB, git's own test) over 1 MiB
  docs-image  a .png/.jpg/.jpeg/.gif/.webp under docs/ over 200 KiB (binary or not)

Known violators live in scripts/binary_size_baseline.txt, one ``path<TAB>rule<TAB>bytes``
line each. A baselined file passes while it stays at or under the recorded size; growing
past it fails again. Shrink the baseline by compressing or removing the file and deleting
its line (or ``--write-baseline``). Do not add lines to let a new big file in.

  python scripts/check_binary_size.py                   # the gate (make binary-size)
  python scripts/check_binary_size.py --write-baseline  # rewrite the baseline from current hits
"""
import argparse
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BINARY_LIMIT = 1024 * 1024
DOCS_IMAGE_LIMIT = 200 * 1024
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SNIFF = 8000


def tracked_files(root):
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]


def is_binary(path):
    with open(path, "rb") as fh:
        return b"\0" in fh.read(SNIFF)


def check_file(root, rel):
    """(rel, rule, size, limit) hits for one tracked path. Missing files (deleted, not staged) are skipped."""
    path = Path(root) / rel
    if not path.is_file() or path.is_symlink():
        return []
    size = path.stat().st_size
    hits = []
    if rel.startswith("docs/") and path.suffix.lower() in IMAGE_EXTS and size > DOCS_IMAGE_LIMIT:
        hits.append((rel, "docs-image", size, DOCS_IMAGE_LIMIT))
    if size > BINARY_LIMIT and is_binary(path):
        hits.append((rel, "binary", size, BINARY_LIMIT))
    return hits


def scan(root, files=None):
    hits = []
    for rel in sorted(files if files is not None else tracked_files(root)):
        hits.extend(check_file(root, rel))
    return hits


def read_baseline(path):
    allowed = {}
    path = Path(path)
    if not path.exists():
        return allowed
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        rel, rule, size = line.split("\t")
        allowed[(rel, rule)] = int(size)
    return allowed


def compare(hits, allowed):
    """(failing hits, stale baseline keys)."""
    seen = set()
    failing = []
    for rel, rule, size, limit in hits:
        cap = allowed.get((rel, rule))
        seen.add((rel, rule))
        if cap is None or size > cap:
            failing.append((rel, rule, size, cap if cap is not None else limit))
    stale = sorted(set(allowed) - seen)
    return failing, stale


HEADER = """\
# Baseline for scripts/check_binary_size.py (docs/specs/finite-parse.md, "Binary size gate").
# One line per known oversized file: path<TAB>rule<TAB>bytes. The file passes while it stays at or
# under that size. Shrink only: compress or remove the file, then delete its line.
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--write-baseline", action="store_true")
    args = ap.parse_args(argv)
    baseline = Path(args.baseline) if args.baseline else Path(args.root) / "scripts" / "binary_size_baseline.txt"
    hits = scan(args.root)
    if args.write_baseline:
        baseline.write_text(HEADER + "".join(f"{r}\t{rule}\t{s}\n" for r, rule, s, _ in hits), encoding="utf-8")
        print(f"binary-size: wrote {len(hits)} entries to {baseline}")
        return 0
    failing, stale = compare(hits, read_baseline(baseline))
    for rel, rule, size, cap in failing:
        print(f"{rel}: {rule}: {size:,} bytes, limit {cap:,}")
    for rel, rule in stale:
        print(f"binary-size: note: baseline entry no longer needed, delete it: {rel} | {rule}")
    if failing:
        print(f"binary-size: FAILED, {len(failing)} file(s) too big. Compress it, keep it out of git, "
              "or (images) store a smaller copy under docs/.")
        return 1
    print(f"binary-size: ok ({len(hits)} known oversized, all in the baseline)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
