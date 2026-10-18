"""Test files must not read the clock at import time (TODAY = date.today() at module level, or a
date.today() default argument). A run that crosses midnight then keeps yesterday while app code
and the fake seed read the new day (Oct 17 strict_run: 3 PG failures in test_managed_rule_armed)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLOCK = {"today", "now", "utcnow"}


def _clock_calls(node):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            f = sub.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            is_time_time = isinstance(f, ast.Attribute) and getattr(f.value, "id", None) == "time" and name == "time"
            if name in CLOCK or is_time_time:
                yield sub.lineno


def import_time_clock_reads(source: str) -> list[int]:
    """Line numbers where a module reads the clock when it is imported."""
    lines = []
    for stmt in ast.parse(source).body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in stmt.args.defaults + [d for d in stmt.args.kw_defaults if d is not None]:
                lines.extend(_clock_calls(d))
        elif not isinstance(stmt, ast.ClassDef):
            lines.extend(_clock_calls(stmt))
    return lines


def test_detector_catches_module_and_default_reads():
    src = ("from datetime import date\nTODAY = date.today()\n"
           "def f(end=date.today()):\n    return date.today()\nT0 = time.time()\nNOON = time(12, 0)\n")
    assert import_time_clock_reads(src) == [2, 3, 5]


def test_no_test_file_reads_the_clock_at_import():
    files = [p for d in ("tests", "platform_app") for p in (ROOT / d).rglob("*.py")
             if p.name.startswith("test_") or p.name == "conftest.py"]
    files.append(ROOT / "conftest.py")
    bad = [f"{p.relative_to(ROOT)}:{n}" for p in files for n in import_time_clock_reads(p.read_text())]
    assert bad == [], "read the date inside the test (the today fixture), not at import: " + ", ".join(bad)
