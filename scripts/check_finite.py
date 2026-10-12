#!/usr/bin/env python3
"""Flag number parsing that can let nan, inf or 1e400 in (docs/specs/finite-parse.md).

Rules (Python files under platform_app/, tests and core/numbers.py excluded):

  float       a ``float(x)`` call in platform_app/apps/** or platform_app/core/**, including
              aliases such as ``builtins.float`` and ``from builtins import float as f``.
              ``float("inf")`` style string literals and ``float()`` are not flagged.
  decimal     ``Decimal(x)`` (or ``decimal.Decimal(x)``) when the argument is not a literal.
              ``Decimal("1")`` and ``Decimal(1)`` are fine.
  field       a WTForms ``FloatField(...)`` or ``DecimalField(...)`` whose ``validators=``
              has no ``Finite(...)`` (apps and core).
  json        ``json.loads`` or ``json.load`` in platform_app/apps/** (use loads_finite),
              including ``import json as j`` then ``j.loads`` and ``from json import loads``.

A hit is allowed when a real comment on its line, or a comment-only line right above it,
carries ``# finite-ok: <reason>`` (the reason is required). The same text inside a string
does not count. Every other hit must be listed in the baseline (scripts/finite_baseline.txt,
one ``path<TAB>rule<TAB>code`` line per hit, matched by content so line numbers can move).
The gate fails on any hit not in the baseline.

  python scripts/check_finite.py                    # the gate (make finite-check)
  python scripts/check_finite.py --list             # every hit, baseline or not
  python scripts/check_finite.py --write-baseline   # rewrite the baseline from current hits

Shrink the baseline by fixing a hit (parse_finite / Finite() / loads_finite) and deleting its
line, or by running --write-baseline after the fix. Never add lines by hand to hide new code.
"""
import argparse
import ast
import io
import re
import sys
import tokenize
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = REPO / "scripts" / "finite_baseline.txt"
ALLOW = re.compile(r"#\s*finite-ok:\s*\S")
FIELD_NAMES = {"FloatField", "DecimalField"}
EXCLUDED_FILES = {"platform_app/core/numbers.py"}


def _name(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _is_test_file(rel):
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _scope(rel):
    if not rel.endswith(".py") or rel in EXCLUDED_FILES or _is_test_file(rel):
        return None
    if rel.startswith("platform_app/apps/"):
        return "apps"
    if rel.startswith("platform_app/core/"):
        return "core"
    return None


def _pragma_lines(source):
    """1-based line numbers whose real comment (not a string) carries the finite-ok pragma."""
    found = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT and ALLOW.search(tok.string):
                found.add(tok.start[0])
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return found
    return found


def _allowed(lines, node, pragmas):
    end = getattr(node, "end_lineno", node.lineno) or node.lineno
    for n in range(node.lineno, end + 1):
        if n in pragmas:
            return True
    above = node.lineno - 1
    return above in pragmas and lines[above - 1].lstrip().startswith("#")


def _imports(tree):
    """Local name -> imported module, and local name -> (module, attribute) for from-imports."""
    modules = {}
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name == "*":
                    continue
                names[alias.asname or alias.name] = (node.module, alias.name)
    return modules, names


def _is_literal(node):
    if isinstance(node, ast.Constant):
        return True
    return isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)) \
        and isinstance(node.operand, ast.Constant)


def _float_call(node, modules, names):
    """True for builtins.float and its aliases, except a string literal or no arguments."""
    func = node.func
    matched = False
    if isinstance(func, ast.Name):
        if func.id == "float":
            matched = True
        else:
            matched = names.get(func.id) == ("builtins", "float")
    elif isinstance(func, ast.Attribute) and func.attr == "float" and isinstance(func.value, ast.Name):
        vid = func.value.id
        matched = vid == "builtins" or modules.get(vid) == "builtins"
    if not matched or not node.args:
        return False
    literal = len(node.args) == 1 and isinstance(node.args[0], ast.Constant) \
        and isinstance(node.args[0].value, str)
    return not literal


def _decimal_call(node, modules, names):
    """True for Decimal(x) when x is not a literal."""
    func = node.func
    matched = False
    if isinstance(func, ast.Name):
        if func.id == "Decimal":
            matched = True
        else:
            matched = names.get(func.id) == ("decimal", "Decimal")
    elif isinstance(func, ast.Attribute) and func.attr == "Decimal" and isinstance(func.value, ast.Name):
        vid = func.value.id
        matched = vid == "decimal" or modules.get(vid) == "decimal"
    if not matched:
        return False
    if len(node.args) == 1 and _is_literal(node.args[0]):
        return False
    return True


def _json_load_call(node, modules, names):
    """True for json.loads / json.load and import aliases of those names."""
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in ("loads", "load") and isinstance(func.value, ast.Name):
        vid = func.value.id
        return vid == "json" or modules.get(vid) == "json"
    if isinstance(func, ast.Name):
        return names.get(func.id) in (("json", "loads"), ("json", "load"))
    return False


def _has_finite(call):
    for kw in call.keywords:
        if kw.arg == "validators":
            return any(isinstance(n, ast.Call) and _name(n.func) == "Finite" for n in ast.walk(kw.value))
    return False


def scan_source(rel, source):
    """Hits in one file as (rel, lineno, rule, code) tuples."""
    scope = _scope(rel)
    if scope is None:
        return []
    tree = ast.parse(source, filename=rel)
    lines = source.splitlines()
    pragmas = _pragma_lines(source)
    modules, names = _imports(tree)
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _name(node.func)
        rule = None
        if _float_call(node, modules, names):
            rule = "float"
        elif _decimal_call(node, modules, names):
            rule = "decimal"
        elif name in FIELD_NAMES and not _has_finite(node):
            rule = "field"
        elif scope == "apps" and _json_load_call(node, modules, names):
            rule = "json"
        if rule and not _allowed(lines, node, pragmas):
            hits.append((rel, node.lineno, rule, lines[node.lineno - 1].strip()))
    return sorted(hits, key=lambda h: (h[0], h[1], h[2]))


def scan(root):
    root = Path(root)
    hits = []
    for path in sorted((root / "platform_app").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if _scope(rel) is None:
            continue
        hits.extend(scan_source(rel, path.read_text(encoding="utf-8")))
    return hits


def key(hit):
    return f"{hit[0]}\t{hit[2]}\t{hit[3]}"


def read_baseline(path):
    path = Path(path)
    if not path.exists():
        return Counter()
    entries = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            entries[line.rstrip("\n")] += 1
    return entries


def compare(hits, baseline):
    """(new hits not covered by the baseline, stale baseline lines no longer seen)."""
    left = Counter(baseline)
    new = []
    for hit in hits:
        k = key(hit)
        if left[k] > 0:
            left[k] -= 1
        else:
            new.append(hit)
    stale = sorted((left - Counter()).elements())
    return new, stale


HEADER = """\
# Baseline for scripts/check_finite.py (docs/specs/finite-parse.md).
# One line per known hit: path<TAB>rule<TAB>stripped source line. Matched by content, not line number.
# Shrink only: fix a hit with parse_finite / Finite() / loads_finite, then delete its line
# (or rerun: python scripts/check_finite.py --write-baseline). Do not add lines for new code.
"""


def write_baseline(path, hits):
    Path(path).write_text(HEADER + "".join(key(h) + "\n" for h in hits), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--list", action="store_true", help="print every hit and exit 0")
    ap.add_argument("--write-baseline", action="store_true")
    args = ap.parse_args(argv)
    baseline_path = Path(args.baseline) if args.baseline else Path(args.root) / "scripts" / "finite_baseline.txt"
    try:
        hits = scan(args.root)
    except SyntaxError as err:
        print(f"finite-check: cannot parse {err.filename}:{err.lineno}: {err.msg}")
        return 1
    if args.list:
        for rel, line, rule, code in hits:
            print(f"{rel}:{line}: {rule}: {code}")
        print(f"finite-check: {len(hits)} hits")
        return 0
    if args.write_baseline:
        write_baseline(baseline_path, hits)
        print(f"finite-check: wrote {len(hits)} hits to {baseline_path}")
        return 0
    new, stale = compare(hits, read_baseline(baseline_path))
    for rel, line, rule, code in new:
        print(f"{rel}:{line}: {rule}: {code}")
    if stale:
        print(f"finite-check: note: {len(stale)} baseline line(s) no longer match; delete them to shrink the baseline:")
        for k in stale:
            print("  " + k.replace("\t", " | "))
    if new:
        print(f"finite-check: FAILED, {len(new)} new hit(s). Use parse_finite(), Finite() or loads_finite() "
              "from platform_app.core.numbers, or add '# finite-ok: <reason>' if the value is not input.")
        return 1
    print(f"finite-check: ok ({len(hits)} hits, all in the baseline)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
