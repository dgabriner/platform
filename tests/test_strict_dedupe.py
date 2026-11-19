"""strict-dedupe: one STRICT gate runs the suite once on SQLite and once on Postgres.

Real suites never run: VENV points at stub tools in tmp_path that log each call.
Make runs with cwd=tmp_path and -f on the repo Makefile, so .env.postgres lives in tmp_path.
"""
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"
STRICT_RUN = ROOT / "scripts" / "strict_run.sh"

STUB = """#!/bin/sh
name=$(basename "$0")
echo "$name ENV_FILE=${ENV_FILE:-} ENGINE=${REQUIRE_DB_ENGINE:-}" >> "$STUB_LOG"
if [ "$name" = flask ]; then echo "abc123 (head)"; fi
if [ "$name" = pytest ]; then
  if [ "$FAIL_SUITE" = pg ] && [ -n "${REQUIRE_DB_ENGINE:-}" ]; then exit 1; fi
  if [ "$FAIL_SUITE" = sqlite ] && [ -z "${REQUIRE_DB_ENGINE:-}" ]; then exit 1; fi
fi
exit 0
"""


def _setup(tmp_path, pg=True):
    venv = tmp_path / "bin"
    venv.mkdir()
    for name in ("pytest", "python", "ruff", "flask", "gitleaks"):
        p = venv / name
        p.write_text(STUB)
        p.chmod(0o755)
    if pg:
        (tmp_path / ".env.postgres").write_text("# stub profile for tests\n")
    return venv


def _make_env(venv=None, **explicit):
    """Minimal env, like env -i: PATH, HOME, VIRTUAL_ENV if set, plus explicit vars."""
    path = os.environ.get("PATH", "")
    if venv is not None:
        path = f"{venv}:{path}"
    env = {"PATH": path}
    home = os.environ.get("HOME")
    if home is not None:
        env["HOME"] = home
    virtual_env = os.environ.get("VIRTUAL_ENV")
    if virtual_env is not None:
        env["VIRTUAL_ENV"] = virtual_env
    env.update(explicit)
    return env


def _gate(tmp_path, venv, fail=""):
    """Run the two strict_run.sh phases the way the script does; return rcs and pytest calls."""
    log = tmp_path / "calls.log"
    env = _make_env(venv, STUB_LOG=str(log), FAIL_SUITE=fail, STRICT="1")
    base = ["make", "--no-print-directory", "-f", str(MAKEFILE), f"VENV={venv}"]
    sq = subprocess.run(base + ["check", "PG_IN_CHECK=0"], cwd=tmp_path, env=env,
                        capture_output=True, text=True)
    pg = subprocess.run(base + ["check-pg"], cwd=tmp_path, env={**env, "ENV_FILE": ".env.postgres"},
                        capture_output=True, text=True)
    calls = [ln for ln in log.read_text().splitlines() if ln.startswith("pytest ")] if log.exists() else []
    return sq, pg, calls


def test_strict_run_uses_the_deduped_commands():
    text = STRICT_RUN.read_text()
    assert re.search(r"^run sqlite .*env -u ENV_FILE STRICT=1 make check PG_IN_CHECK=0$", text, re.M)
    assert re.search(r'^run pg .*env ENV_FILE=.env.postgres STRICT=1 make "\$\{PG_ARGS\[@\]\}"$', text, re.M)
    assert "PG_ARGS=(check-pg)" in text and "PG_ARGS=(check)" in text


def test_gate_runs_one_sqlite_and_one_pg_suite(tmp_path):
    sq, pg, calls = _gate(tmp_path, _setup(tmp_path))
    assert sq.returncode == 0, sq.stdout + sq.stderr
    assert pg.returncode == 0, pg.stdout + pg.stderr
    assert calls == [
        "pytest ENV_FILE= ENGINE=",
        "pytest ENV_FILE=.env.postgres ENGINE=postgresql",
    ]


def test_plain_check_still_runs_test_pg_by_default(tmp_path):
    venv = _setup(tmp_path)
    log = tmp_path / "calls.log"
    env = _make_env(venv, STUB_LOG=str(log), FAIL_SUITE="")
    r = subprocess.run(["make", "-f", str(MAKEFILE), f"VENV={venv}", "check"], cwd=tmp_path, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sum(ln.startswith("pytest ") for ln in log.read_text().splitlines()) == 2


def test_strict_missing_env_postgres_still_fails(tmp_path):
    sq, pg, calls = _gate(tmp_path, _setup(tmp_path, pg=False))
    assert sq.returncode == 0
    assert pg.returncode != 0
    assert "FAILED in STRICT mode, skipped gates: test-pg" in pg.stdout
    assert calls == ["pytest ENV_FILE= ENGINE="]


def test_mutant_failing_pg_test_fails_gate(tmp_path):
    sq, pg, _ = _gate(tmp_path, _setup(tmp_path), fail="pg")
    assert sq.returncode == 0
    assert pg.returncode != 0


def test_mutant_failing_sqlite_test_fails_gate(tmp_path):
    sq, _, _ = _gate(tmp_path, _setup(tmp_path), fail="sqlite")
    assert sq.returncode != 0


def test_gate_scrubs_inherited_engine_and_make_env(tmp_path, monkeypatch):
    monkeypatch.setenv("REQUIRE_DB_ENGINE", "postgresql")
    monkeypatch.setenv("ENGINE", "postgresql")
    monkeypatch.setenv("STRICT", "1")
    monkeypatch.setenv("MAKEFLAGS", "ENGINE=postgresql")
    monkeypatch.setenv("MAKELEVEL", "2")
    monkeypatch.setenv("FOO_DB_URL", "x")
    sq, pg, calls = _gate(tmp_path, _setup(tmp_path))
    assert sq.returncode == 0, sq.stdout + sq.stderr
    assert pg.returncode == 0, pg.stdout + pg.stderr
    assert calls == [
        "pytest ENV_FILE= ENGINE=",
        "pytest ENV_FILE=.env.postgres ENGINE=postgresql",
    ]


GATES = ["lint", "finite-check", "binary-size", "hooks-test", "test", "migrations-check", "secrets"]


def test_check_without_pg_names_all_seven_gates(tmp_path):
    env = _make_env(tmp_path / "bin")
    r = subprocess.run(["make", "-n", "--debug=b", "-f", str(MAKEFILE), f"VENV={tmp_path}/bin",
                        "check", "PG_IN_CHECK=0"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    remade = re.findall(r"Must remake target '([^']+)'", r.stdout)
    assert [t for t in remade if t != "check"] == GATES
