"""scripts/box_restore.sh: syntax, shellcheck, and --dry-run against stubbed system tools.

Hermetic: dpkg-query, pg_lsclusters, pg_isready, psql, sudo, apt-get, pg_createcluster and
pg_ctlcluster are shell stubs on PATH that log every call; nothing touches the real box.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "box_restore.sh"
MUTATORS = ("apt-get", "pg_createcluster", "pg_ctlcluster", "CREATE ", "ALTER ", "pip install", "-m venv")

STUBS = {
    "dpkg-query": 'echo "dpkg-query $*" >> "$STUB_LOG"\n'
                  '[ "$STUB_PKGS" = installed ] && { printf "install ok installed"; exit 0; }\nexit 1\n',
    "pg_lsclusters": 'echo "pg_lsclusters $*" >> "$STUB_LOG"\n'
                     '[ -n "$STUB_CLUSTER" ] && echo "17 main 5432 $STUB_CLUSTER postgres /var/lib/x /var/log/x"\n'
                     "exit 0\n",
    "pg_isready": 'echo "pg_isready $*" >> "$STUB_LOG"\nexit 0\n',
    "psql": 'echo "psql $*" >> "$STUB_LOG"\n'
            'case "$*" in\n'
            '  *pg_roles*) printf "%s\\n" "$STUB_ROLE" ;;\n'
            '  *pg_database*) printf "%s\\n" "$STUB_DB" ;;\n'
            '  *pg_extension*) printf "%s\\n" "$STUB_EXT" ;;\n'
            '  *"SELECT 1"*) echo 1 ;;\n'
            "esac\nexit 0\n",
    "sudo": 'echo "sudo $*" >> "$STUB_LOG"\n[ "$1" = -u ] && shift 2\nexec "$@"\n',
    "apt-get": 'echo "apt-get $*" >> "$STUB_LOG"\nexit 0\n',
    "pg_createcluster": 'echo "pg_createcluster $*" >> "$STUB_LOG"\nexit 0\n',
    "pg_ctlcluster": 'echo "pg_ctlcluster $*" >> "$STUB_LOG"\nexit 0\n',
}

ENV_TEXT = (
    "DATABASE_URL=postgresql://hello:s3cret@127.0.0.1:5432/hello\n"
    "TEST_DATABASE_URL=postgresql://hello:s3cret@127.0.0.1:5432/hello_test\n"
)


class Box:
    def __init__(self, tmp: Path):
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, body in STUBS.items():
            p = self.bin / name
            p.write_text("#!/bin/bash\n" + body)
            p.chmod(0o755)
        self.log = tmp / "calls.log"
        self.log.write_text("")
        self.env_file = tmp / ".env.postgres"
        self.env_file.write_text(ENV_TEXT)
        # A venv whose python is the interpreter running these tests, so the pins match.
        self.venv = tmp / "venv"
        (self.venv / "bin").mkdir(parents=True)
        py = self.venv / "bin" / "python"
        py.write_text(f'#!/bin/bash\nexec "{sys.executable}" "$@"\n')
        py.chmod(0o755)
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(tmp),
            "STUB_LOG": str(self.log),
            "ENV_FILE": str(self.env_file),
            "VENV": str(self.venv),
            "HELLO_DB_REPO": str(ROOT),
            "STUB_PKGS": "installed",
            "STUB_CLUSTER": "online",
            "STUB_ROLE": "t",
            "STUB_DB": "1",
            "STUB_EXT": "1",
        }

    def run(self, *args, **stub):
        env = dict(self.env, **stub)
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True,
                              timeout=60)

    def calls(self):
        return self.log.read_text()


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def assert_no_changes(box):
    calls = box.calls()
    for word in MUTATORS:
        assert word not in calls, f"dry run called {word!r}:\n{calls}"


def test_bash_syntax():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_shellcheck_clean():
    r = subprocess.run(["shellcheck", str(SCRIPT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_help_and_bad_flag(box):
    r = box.run("--help")
    assert r.returncode == 0 and "--dry-run" in r.stdout
    assert box.run("--frobnicate").returncode == 2


def test_dry_run_all_in_place(box):
    r = box.run("--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DRY RUN: 10 ok, 0 would change, 0 failed" in r.stdout
    assert_no_changes(box)
    assert "s3cret" not in r.stdout


def test_dry_run_fresh_box_changes_nothing(box):
    r = box.run("--dry-run", STUB_PKGS="missing", STUB_CLUSTER="", STUB_ROLE="", STUB_DB="", STUB_EXT="")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "WOULD  install packages: postgresql-17 postgresql-17-postgis-3 postgresql-client-17 make gitleaks" in r.stdout
    assert "0 failed" in r.stdout
    assert_no_changes(box)


def test_dry_run_cluster_down_role_missing(box):
    r = box.run("--dry-run", STUB_CLUSTER="down", STUB_ROLE="")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "WOULD  start cluster 17/main (was down)" in r.stdout
    assert_no_changes(box)


def test_dry_run_role_and_db_missing_on_running_cluster(box):
    r = box.run("--dry-run", STUB_ROLE="", STUB_DB="")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "WOULD  create role hello" in r.stdout
    assert "WOULD  create database hello owned by hello" in r.stdout
    assert "WOULD  create database hello_test owned by hello" in r.stdout
    assert_no_changes(box)
    assert "s3cret" not in r.stdout


def test_real_run_fixes_what_is_missing(box):
    r = box.run(STUB_CLUSTER="down", STUB_ROLE="f", STUB_EXT="")
    assert r.returncode == 0, r.stdout + r.stderr
    calls = box.calls()
    assert "pg_ctlcluster 17 main start" in calls
    assert "ALTER ROLE hello CREATEDB" in calls
    psql_lines = [ln for ln in calls.splitlines() if ln.startswith("psql ")]
    assert sum("CREATE EXTENSION IF NOT EXISTS postgis" in ln for ln in psql_lines) == 2
    assert "sudo -u postgres psql" in calls
    assert "apt-get" not in calls and "pg_createcluster" not in calls
    assert "PASS: " in r.stdout


def test_missing_env_file_fails(box, tmp_path):
    r = box.run("--dry-run", ENV_FILE=str(tmp_path / "nope"))
    assert r.returncode == 1
    assert "env file" in r.stdout and "not found" in r.stdout


def test_test_db_must_end_in_test(box):
    box.env_file.write_text(ENV_TEXT.replace("/hello_test", "/hello_qa"))
    r = box.run("--dry-run")
    assert r.returncode == 1 and "must end in _test" in r.stdout
