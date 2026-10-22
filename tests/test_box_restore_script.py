"""scripts/box_restore.sh: syntax, shellcheck, and --dry-run against stubbed system tools.

Hermetic: dpkg-query, pg_lsclusters, pg_isready, psql, sudo, apt-get, pg_createcluster,
pg_ctlcluster, pgrep, python3 (for -m venv) and the venv's python and pip are shell stubs that log
every call; nothing touches the real box, its Postgres or its venv.
"""
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "box_restore.sh"
MUTATORS = ("apt-get", "pg_createcluster", "pg_ctlcluster", "CREATE ", "ALTER ", "pip ", "-m venv")
PASSWORD = "s3cret-Pw"

# The venv's own python (answers the pin check) and pip (records an install).
VENV_PY = ('echo "venv-python $*" >> "$STUB_LOG"\ncat > /dev/null\n'
           '{ [ "$STUB_PINS" = ok ] || [ -e "$STUB_DIR/pip-ran" ]; } && exit 0\n'
           'echo "flask 0.0 (want 3.1.3)"\nexit 1\n')
VENV_PIP = 'echo "pip $*" >> "$STUB_LOG"\ntouch "$STUB_DIR/pip-ran"\nexit 0\n'

STUBS = {
    "dpkg-query": 'echo "dpkg-query $*" >> "$STUB_LOG"\n'
                  '[ "$STUB_PKGS" = installed ] && { printf "install ok installed"; exit 0; }\nexit 1\n',
    "pg_lsclusters": 'echo "pg_lsclusters $*" >> "$STUB_LOG"\n'
                     '[ -n "$STUB_CLUSTER" ] && echo "17 main 5432 $STUB_CLUSTER postgres /var/lib/x /var/log/x"\n'
                     "exit 0\n",
    "pg_isready": 'echo "pg_isready $*" >> "$STUB_LOG"\nexit 0\n',
    # argv goes to STUB_LOG, stdin (the SQL that may hold a password) to STUB_STDIN
    # STUB_LOGIN=bad fails the login as the app role; STUB_FAIL_CREATE=1 fails CREATE ROLE the way
    # psql does at default verbosity, echoing the statement (password and all) to stderr.
    "psql": 'echo "psql $*" >> "$STUB_LOG"\n'
            'case "$*" in\n'
            '  *pg_roles*) printf "%s\\n" "$STUB_ROLE" ;;\n'
            '  *pg_database*) printf "%s\\n" "$STUB_DB" ;;\n'
            '  *pg_extension*) printf "%s\\n" "$STUB_EXT" ;;\n'
            '  *"-U "*) [ "$STUB_LOGIN" = bad ] && { echo "psql: FATAL: password authentication failed" >&2; exit 2; }\n'
            '           echo 1 ;;\n'
            '  *) sql=$(cat); printf "%s\\n" "$sql" >> "$STUB_STDIN"\n'
            '     case "$sql" in *"CREATE ROLE"*)\n'
            '       [ -n "$STUB_ENVDIR" ] && ls -A "$STUB_ENVDIR" > "$STUB_DIR/dir-at-create"\n'
            '       if [ "$STUB_FAIL_CREATE" = 1 ]; then\n'
            '         line=$(printf "%s\\n" "$sql" | grep "CREATE ROLE")\n'
            '         printf "psql:<stdin>:6: ERROR:  syntax error at or near \\"user\\"\\nLINE 1: %s\\n" "$line" >&2\n'
            '         exit 3\n'
            '       fi ;;\n'
            '     esac ;;\n'
            "esac\nexit 0\n",
    "sudo": 'echo "sudo $*" >> "$STUB_LOG"\n[ "$1" = -n ] || { echo "sudo without -n" >&2; exit 9; }\nshift\n'
            '[ "$1" = -u ] && shift 2\nexec "$@"\n',
    "apt-get": 'echo "apt-get $*" >> "$STUB_LOG"\nexit 0\n',
    "pg_createcluster": 'echo "pg_createcluster $*" >> "$STUB_LOG"\nexit 0\n',
    "pg_ctlcluster": 'echo "pg_ctlcluster $*" >> "$STUB_LOG"\nexit 0\n',
    "pgrep": 'echo "pgrep $*" >> "$STUB_LOG"\n[ "$STUB_BUSY" = 1 ] && exit 0\nexit 1\n',
    "python3": 'if [ "$1" = -m ] && [ "$2" = venv ]; then\n'
               '  echo "python3 -m venv $3" >> "$STUB_LOG"\n  mkdir -p "$3/bin"\n'
               '  cp "$STUB_DIR/venv-python" "$3/bin/python"; cp "$STUB_DIR/venv-pip" "$3/bin/pip"\n  exit 0\nfi\n'
               'echo "python3 $*" >> "$STUB_LOG"\nexit 1\n',
}


def env_text(password=PASSWORD):
    return (f"DATABASE_URL=postgresql://hello:{password}@127.0.0.1:5432/hello\n"
            f"TEST_DATABASE_URL=postgresql://hello:{password}@127.0.0.1:5432/hello_test\n")


def _script(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class Box:
    def __init__(self, tmp: Path):
        self.dir = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, body in STUBS.items():
            _script(self.bin / name, body)
        _script(tmp / "venv-python", VENV_PY)
        _script(tmp / "venv-pip", VENV_PIP)
        self.log = tmp / "calls.log"
        self.log.write_text("")
        self.stdin = tmp / "stdin.log"
        self.stdin.write_text("")
        self.env_file = tmp / ".env.postgres"
        self.env_file.write_text(env_text())
        self.env_file.chmod(0o600)
        self.venv = tmp / "venv"
        (self.venv / "bin").mkdir(parents=True)
        shutil.copy(tmp / "venv-python", self.venv / "bin" / "python")
        shutil.copy(tmp / "venv-pip", self.venv / "bin" / "pip")
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(tmp),
            "STUB_LOG": str(self.log),
            "STUB_STDIN": str(self.stdin),
            "STUB_DIR": str(tmp),
            "ENV_FILE": str(self.env_file),
            "VENV": str(self.venv),
            "HELLO_DB_REPO": str(ROOT),
            "STUB_PKGS": "installed",
            "STUB_CLUSTER": "online",
            "STUB_ROLE": "t",
            "STUB_DB": "1",
            "STUB_EXT": "1",
            "STUB_PINS": "ok",
            "STUB_BUSY": "0",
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


def test_help_prints_only_usage_and_bad_flag(box):
    r = box.run("--help")
    assert r.returncode == 0 and r.stdout.startswith("usage: scripts/box_restore.sh [--dry-run]")
    assert "--dry-run" in r.stdout and len(r.stdout.splitlines()) <= 8
    assert "set -uo" not in r.stdout and "#" not in r.stdout
    assert box.calls() == ""  # --help checks nothing
    assert box.run("--frobnicate").returncode == 2


def test_dry_run_all_in_place(box):
    r = box.run("--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DRY RUN: 11 ok, 0 would change, 0 failed" in r.stdout
    assert_no_changes(box)
    assert PASSWORD not in r.stdout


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
    assert PASSWORD not in r.stdout


def test_real_run_fixes_what_is_missing(box):
    r = box.run(STUB_CLUSTER="down", STUB_ROLE="f", STUB_EXT="")
    assert r.returncode == 0, r.stdout + r.stderr
    calls = box.calls()
    assert "sudo -n pg_ctlcluster 17 main start" in calls
    sql = box.stdin.read_text()
    assert 'ALTER ROLE "hello" CREATEDB' in sql
    assert sql.count("CREATE EXTENSION IF NOT EXISTS postgis") == 2
    assert "sudo -n -u postgres psql" in calls
    assert "apt-get" not in calls and "pg_createcluster" not in calls
    assert "PASS: " in r.stdout


@pytest.mark.parametrize("raw,decoded", [(PASSWORD, PASSWORD), ("p%40ss%2Fw%27x", "p@ss/w'x")])
def test_password_never_in_argv_and_is_url_decoded(box, raw, decoded):
    box.env_file.write_text(env_text(raw))
    r = box.run(STUB_ROLE="", STUB_DB="", STUB_EXT="")
    assert r.returncode == 0, r.stdout + r.stderr
    calls = box.calls()
    assert decoded not in calls and raw not in calls          # no stub ever saw it in argv
    assert decoded not in r.stdout + r.stderr
    sql = box.stdin.read_text()
    assert "CREATE ROLE \"hello\" LOGIN PASSWORD '" + decoded.replace("'", "''") + "' CREATEDB;" in sql
    assert 'CREATE DATABASE "hello" OWNER "hello"' in sql and 'CREATE DATABASE "hello_test" OWNER "hello"' in sql


def test_create_role_session_silences_server_logs_first(box):
    r = box.run(STUB_ROLE="")
    assert r.returncode == 0, r.stdout + r.stderr
    sql = box.stdin.read_text()
    create = sql.index("CREATE ROLE")
    for line in ("\\set VERBOSITY terse", "SET log_min_error_statement = panic;", "SET log_statement = 'none';",
                 "SET log_min_duration_statement = -1;", "SET pg_stat_statements.track_utility = off;"):
        assert -1 < sql.find(line) < create, line


@pytest.mark.parametrize("fresh,raw", [(False, PASSWORD), (False, "p%40ss%2Fw%27x"), (True, None)])
def test_failed_create_role_never_shows_the_password(box, tmp_path, fresh, raw):
    env = tmp_path / "fresh.env" if fresh else box.env_file
    if not fresh:
        env.write_text(env_text(raw))
    r = box.run(ENV_FILE=str(env), STUB_ROLE="", STUB_FAIL_CREATE="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL   create role hello" in r.stdout
    assert "LINE 1: CREATE ROLE" in r.stderr and "[password hidden]" in r.stderr   # psql output is shown, scrubbed
    if fresh:
        pw = box.stdin.read_text().split("PASSWORD '", 1)[1].split("'", 1)[0]
        assert len(pw) == 48
    else:
        pw = raw.replace("%40", "@").replace("%2F", "/").replace("%27", "'")
    out = r.stdout + r.stderr
    assert pw not in out and pw.replace("'", "''") not in out and pw not in box.calls()
    if fresh:                                    # no env file and no temp file left with an unused password
        assert not env.exists() and not list(tmp_path.glob(".fresh.env.*"))


def test_fresh_env_temp_file_is_written_before_create_role(box, tmp_path):
    envdir = tmp_path / "envdir"
    envdir.mkdir()
    env = envdir / "fresh.env"
    r = box.run(ENV_FILE=str(env), STUB_ROLE="", STUB_ENVDIR=str(envdir))
    assert r.returncode == 0, r.stdout + r.stderr
    at_create = (tmp_path / "dir-at-create").read_text().split()
    assert "fresh.env" not in at_create and [n for n in at_create if n.startswith(".fresh.env.")]
    assert os.listdir(envdir) == ["fresh.env"]


def test_two_fresh_runs_make_different_passwords(box, tmp_path):
    pws = []
    for name in ("a.env", "b.env"):
        env = tmp_path / name
        r = box.run(ENV_FILE=str(env), STUB_ROLE="")
        assert r.returncode == 0, r.stdout + r.stderr
        pws.append(_secret_in(box, env)[0])
    assert pws[0] != pws[1]


def test_login_failure_message_has_no_password(box):
    r = box.run(STUB_LOGIN="bad")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL   login as hello to hello_test" in r.stdout
    assert PASSWORD not in r.stdout + r.stderr


@pytest.mark.parametrize("name", ["user", "all", "public", "current_user", "session_user", "none", "default",
                                  "select", "postgres", "pg_review", "Hello", "a" * 64])
@pytest.mark.parametrize("where", ["role", "db"])
def test_reserved_or_unsafe_names_are_refused_before_any_sql(box, name, where):
    if where == "role":
        text = env_text().replace("//hello:", f"//{name}:")
    else:
        text = env_text().replace("/hello\n", f"/{name}\n")
    box.env_file.write_text(text)
    r = box.run(STUB_ROLE="")
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"name '{name}'" in r.stdout
    assert "psql" not in box.calls() and box.stdin.read_text() == ""
    assert PASSWORD not in r.stdout + r.stderr


def test_ordinary_names_containing_keywords_are_allowed(box):
    box.env_file.write_text(env_text().replace("//hello:", "//app_user:"))
    r = box.run("--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_sudo_call_is_non_interactive(box):
    r = box.run(STUB_PKGS="missing", STUB_CLUSTER="down", STUB_ROLE="")
    assert "sudo without -n" not in r.stderr
    sudo_lines = [ln for ln in box.calls().splitlines() if ln.startswith("sudo ")]
    assert sudo_lines and all(ln.startswith("sudo -n ") for ln in sudo_lines)


# --- venv --------------------------------------------------------------------------------------
def test_dry_run_pin_mismatch_makes_no_pip_call(box):
    r = box.run("--dry-run", STUB_PINS="bad")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "pins off: flask 0.0 (want 3.1.3)" in r.stdout
    assert "WOULD  pip install -r requirements-dev.txt" in r.stdout
    assert "pip " not in box.calls() and "-m venv" not in box.calls()


def test_dry_run_missing_venv_makes_no_venv_or_pip_call(box):
    shutil.rmtree(box.venv)
    r = box.run("--dry-run")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "WOULD  create venv" in r.stdout
    assert "pip " not in box.calls() and "-m venv" not in box.calls()
    assert not box.venv.exists()


def test_real_run_pin_mismatch_installs(box):
    r = box.run(STUB_PINS="bad")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"pip install -q -r {ROOT / 'requirements-dev.txt'}" in box.calls()
    assert "WARN" in r.stdout and "FIXED  pip install" in r.stdout


def test_real_run_missing_venv_creates_it(box):
    shutil.rmtree(box.venv)
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"python3 -m venv {box.venv}" in box.calls() and "pip install -q -r" in box.calls()
    assert (box.venv / "bin" / "python").exists()


@pytest.mark.parametrize("missing", [False, True])
def test_venv_change_refused_while_pytest_or_make_runs(box, missing):
    if missing:
        shutil.rmtree(box.venv)
    r = box.run(STUB_PINS="bad", STUB_BUSY="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refused, a pytest or make process is running" in r.stdout
    assert "pip " not in box.calls() and "-m venv" not in box.calls()


# --- settings ----------------------------------------------------------------------------------
# --- the env file --------------------------------------------------------------------------------
def _secret_in(box, env_path):
    text = env_path.read_text()
    pw = text.split("postgresql://hello:", 1)[1].split("@", 1)[0]
    assert len(pw) == 48 and all(c in "0123456789abcdef" for c in pw)
    return pw, text


def test_dry_run_missing_env_file_writes_nothing(box, tmp_path):
    env = tmp_path / "fresh.env"
    r = box.run("--dry-run", ENV_FILE=str(env), STUB_ROLE="")
    assert r.returncode == 3, r.stdout + r.stderr
    assert "WOULD  create role hello" in r.stdout and f"WOULD  write {env} (mode 600" in r.stdout
    assert not env.exists()
    assert_no_changes(box)


def test_missing_env_file_is_created_0600_with_a_random_password_never_shown(box, tmp_path):
    env = tmp_path / "fresh.env"
    r = box.run(ENV_FILE=str(env), STUB_ROLE="", STUB_DB="", STUB_EXT="")
    assert r.returncode == 0, r.stdout + r.stderr
    assert oct(env.stat().st_mode & 0o777) == "0o600"
    pw, text = _secret_in(box, env)
    assert "hello_test" in text and "replace-me" not in text and "USER:PASSWORD" not in text
    assert pw not in r.stdout + r.stderr and pw not in box.calls()       # never echoed, never in argv
    assert f"CREATE ROLE \"hello\" LOGIN PASSWORD '{pw}' CREATEDB;" in box.stdin.read_text()
    assert not list(tmp_path.glob(".fresh.env.*"))
    r2 = box.run(ENV_FILE=str(env))                                       # idempotent: same file, same password
    assert r2.returncode == 0 and _secret_in(box, env)[0] == pw


@pytest.mark.parametrize("createdb", ["t", "f"])
def test_missing_env_file_with_existing_role_changes_nothing(box, tmp_path, createdb):
    env = tmp_path / "fresh.env"
    r = box.run(ENV_FILE=str(env), STUB_ROLE=createdb)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "role hello exists but" in r.stdout and "copy or symlink" in r.stdout
    assert not env.exists() and not list(tmp_path.glob(".fresh.env.*"))
    assert "ALTER" not in box.stdin.read_text() and "PASSWORD" not in box.stdin.read_text()
    assert "grant CREATEDB" not in r.stdout


def test_group_readable_env_file_is_reported_then_chmodded(box):
    box.env_file.chmod(0o644)
    r = box.run("--dry-run")
    assert r.returncode == 3 and "WARN" in r.stdout and "WOULD  chmod 600" in r.stdout
    assert oct(box.env_file.stat().st_mode & 0o777) == "0o644"            # dry run only reports
    assert "OK     login as hello to hello_test" in r.stdout                  # and still checks the database
    r = box.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FIXED  chmod 600" in r.stdout
    assert oct(box.env_file.stat().st_mode & 0o777) == "0o600"
    assert PASSWORD not in r.stdout


def test_dangling_env_symlink_is_refused(box, tmp_path):
    link = tmp_path / "link.env"
    link.symlink_to(tmp_path / "gone.env")
    r = box.run("--dry-run", ENV_FILE=str(link))
    assert r.returncode == 1 and "dangling symlink" in r.stdout


def test_test_db_must_end_in_test(box):
    box.env_file.write_text(env_text().replace("/hello_test", "/hello_qa"))
    r = box.run("--dry-run")
    assert r.returncode == 1 and "must end in _test" in r.stdout


def test_header_explains_no_errexit():
    head = SCRIPT.read_text().split("\nset -uo pipefail\n", 1)[0]
    assert "without -e" in head
    assert "set -e" not in SCRIPT.read_text().replace("set -euo", "")
    assert os.access(SCRIPT, os.X_OK)


# --- a real throwaway Postgres: the server log --------------------------------------------------
PG_BIN = Path("/usr/lib/postgresql/17/bin")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def throwaway_pg(tmp_path):
    """A private cluster on a spare port (trust auth, socket in tmp, log_statement=ddl like a
    hardened box would log); stopped after. Only dummy passwords ever reach it."""
    if not (PG_BIN / "initdb").exists() or shutil.which("psql") is None:
        pytest.skip("Postgres 17 server binaries not installed")
    data, sock, log = tmp_path / "pgdata", tmp_path / "sock", tmp_path / "server.log"
    sock.mkdir()
    port = _free_port()
    subprocess.run([str(PG_BIN / "initdb"), "-D", str(data), "-A", "trust", "-U", "postgres"],
                   check=True, capture_output=True)
    subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(data), "-l", str(log), "-w", "start", "-o",
                    f"-p {port} -k {sock} -c listen_addresses=127.0.0.1 -c log_statement=ddl"], check=True, capture_output=True)
    try:
        yield {"port": port, "sock": sock, "log": log}
    finally:
        subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"],
                       capture_output=True)


def _pg(pg, sql):
    return subprocess.run(["psql", "-X", "-h", str(pg["sock"]), "-p", str(pg["port"]), "-U", "postgres",
                           "-d", "postgres"], input=sql, capture_output=True, text=True)


def test_failed_create_role_keeps_password_out_of_real_server_log(box, throwaway_pg):
    pg = throwaway_pg
    # control: at the server defaults, a failing CREATE ROLE puts its password in the log
    _pg(pg, "CREATE ROLE hello LOGIN;\nCREATE ROLE hello LOGIN PASSWORD 'control-pw-7f3a';\n")
    time.sleep(0.3)
    assert "control-pw-7f3a" in pg["log"].read_text(), "control failed: the test cannot see a leak"
    # the script: its role check is told the role is missing, so its CREATE ROLE fails (already exists)
    for name in ("psql", "pg_isready"):
        (box.bin / name).unlink()
    real_psql = shutil.which("psql", path="/usr/bin:/bin")
    _script(box.bin / "psql", f'case "$*" in *pg_roles*) exit 0 ;; esac\nexec {real_psql} "$@"\n')
    _script(box.bin / "pg_lsclusters", f'echo "17 main {pg["port"]} online postgres /x /x"\n')
    secret = "dummy-pw-'q-9c41"
    raw = secret.replace("'", "%27")
    box.env_file.write_text(env_text(raw).replace(":5432/", f":{pg['port']}/"))
    r = box.run(PGHOST=str(pg["sock"]), PGUSER="postgres")
    time.sleep(0.3)
    server_log = pg["log"].read_text()
    assert 'role "hello" already exists' in server_log + r.stderr
    assert "FAIL   create role hello" in r.stdout
    for leaked in (secret, secret.replace("'", "''")):
        assert leaked not in r.stdout + r.stderr
        assert leaked not in server_log
