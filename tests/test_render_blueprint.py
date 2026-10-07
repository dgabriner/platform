"""C6: render.yaml is a valid, offline-checked Render Blueprint for the staging stack.

Nothing here talks to Render or the network. The checks tie the Blueprint to the repo: every
command it runs exists, every env var it sets is read by our code, secrets are `sync: false`,
and staging stays offline. See docs/deploy.md.
"""
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from platform_app import BASE_DIR
from platform_app.core.config import _bool

ROOT = Path(BASE_DIR)
BLUEPRINT = ROOT / "render.yaml"
DOCKER_WORKDIR = "/app"  # Dockerfile WORKDIR; COPY . . puts the repo there

# Render plan ids (render.com/docs/blueprint-spec, Oct 2026). The web service needs a paid plan
# because preDeployCommand is paid only; workers have no free plan; free Postgres expires after
# 30 days and has no backups, so it is not allowed here either.
PAID_SERVICE_PLANS = {"0.5c-512mb", "1c-2g", "2c-4g", "starter", "standard"}
PAID_DB_PLANS = {"0.1c-256mb", "0.5c-1g", "1c-2g", "basic-256mb", "basic-1gb"}
REGIONS = {"oregon", "ohio", "virginia", "frankfurt", "singapore"}
SECRET_NAME = re.compile(r"(SECRET|PASSWORD|TOKEN|WEBHOOK|_KEY$|DATABASE_URL)")


def _load():
    with BLUEPRINT.open() as fh:
        return yaml.safe_load(fh)


@pytest.fixture(scope="module")
def bp():
    return _load()


def _services(bp, kind):
    return [s for s in bp.get("services", []) if s["type"] == kind]


def _env_entries(bp):
    """(owner, entry) for every env var in services and groups."""
    for svc in bp.get("services", []):
        for e in svc.get("envVars", []):
            yield svc["name"], e
    for grp in bp.get("envVarGroups", []):
        for e in grp.get("envVars", []):
            yield grp["name"], e


def _env_for(bp, svc):
    """Effective plain env values for one service (groups first, then the service's own)."""
    groups = {g["name"]: g for g in bp.get("envVarGroups", [])}
    out = {}
    for e in svc.get("envVars", []):
        if "fromGroup" in e:
            for ge in groups[e["fromGroup"]]["envVars"]:
                out[ge["key"]] = ge
    for e in svc.get("envVars", []):
        if "key" in e:
            out[e["key"]] = e
    return out


def _env_names_read_by_code():
    """Every env var name our code reads: os.environ.get("X"), os.environ["X"], _bool("X"),
    and ${X} / $X in shell scripts."""
    names = set()
    py_pat = re.compile(r"""(?:os\.environ\.get|os\.environ\[|os\.getenv|_bool)\(?\s*["']([A-Z][A-Z0-9_]+)["']""")
    files = list((ROOT / "platform_app").rglob("*.py")) + [ROOT / "wsgi.py", ROOT / "gunicorn.conf.py"]
    files += list((ROOT / "deploy").glob("*.py"))
    for f in files:
        if "/tests/" in str(f):
            continue
        names |= set(py_pat.findall(f.read_text()))
    sh_pat = re.compile(r"\$\{?([A-Z][A-Z0-9_]+)")
    for f in (ROOT / "deploy").glob("*.sh"):
        names |= set(sh_pat.findall(f.read_text()))
    return names


def test_blueprint_parses_with_one_web_one_worker_one_database(bp):
    assert set(bp) <= {"services", "databases", "envVarGroups", "previews", "projects", "ungrouped"}
    assert len(_services(bp, "web")) == 1
    assert len(_services(bp, "worker")) == 1
    assert len(bp["databases"]) == 1
    names = [s["name"] for s in bp["services"]] + [d["name"] for d in bp["databases"]]
    assert len(names) == len(set(names)), "resource names must be unique"


def test_services_build_the_repo_dockerfile_from_main_and_auto_deploy(bp):
    db = bp["databases"][0]
    for svc in bp["services"]:
        assert svc["runtime"] == "docker"
        assert (ROOT / svc.get("dockerfilePath", "./Dockerfile")).is_file()
        assert svc["branch"] == "main", "staging builds from main"
        # Quoted "off" in YAML; bare off would parse as False. A sync must never deploy by itself (T3).
        assert svc["autoDeployTrigger"] == "off", "no auto deploy: every deploy needs Danny's go-ahead"
        assert svc["plan"] in PAID_SERVICE_PLANS
        assert svc["region"] in REGIONS and svc["region"] == db["region"], "same region as the database"


def test_database_is_paid_postgres_17_with_small_disk(bp):
    db = bp["databases"][0]
    assert db["plan"] in PAID_DB_PLANS, "free Postgres expires after 30 days and has no backups"
    assert str(db["postgresMajorVersion"]) == "17", "same major version as the box"
    assert db["diskSizeGB"] == 1 or db["diskSizeGB"] % 5 == 0
    assert db["diskSizeGB"] <= 10, "storage cannot shrink later; start small"


def test_web_command_is_gunicorn_with_repo_config(bp):
    web = _services(bp, "web")[0]
    argv = shlex.split(web["dockerCommand"])
    assert argv[0] == "gunicorn"
    assert (ROOT / argv[argv.index("-c") + 1]).is_file()
    module, _, attr = argv[-1].partition(":")
    assert (ROOT / f"{module}.py").is_file() and attr == "app"
    assert "gunicorn==" in (ROOT / "requirements.txt").read_text()


def test_worker_command_is_the_registered_flask_worker(bp, app):
    worker = _services(bp, "worker")[0]
    argv = shlex.split(worker["dockerCommand"])
    assert argv[:3] == ["flask", "--app", "wsgi"]
    assert argv[3] in app.cli.commands, f"`flask {argv[3]}` is not a registered command"
    assert argv[3] == "worker"


def test_predeploy_runs_the_repo_script_that_migrates(bp, app):
    web = _services(bp, "web")[0]
    argv = shlex.split(web["preDeployCommand"])
    assert argv[0] == "sh" and argv[1].startswith(DOCKER_WORKDIR + "/")
    script = ROOT / argv[1][len(DOCKER_WORKDIR) + 1:]
    assert script.is_file()
    body = script.read_text()
    assert "set -e" in body
    assert "python deploy/predeploy_db.py" in body and (ROOT / "deploy/predeploy_db.py").is_file()
    assert "flask --app wsgi db upgrade" in body
    assert "db" in app.cli.commands and "seed" in app.cli.commands
    assert "preDeployCommand" not in _services(bp, "worker")[0], "only the web deploy migrates"


def test_health_check_path_is_public_and_healthy(bp, client):
    web = _services(bp, "web")[0]
    path = web["healthCheckPath"]
    resp = client.get(path)
    assert resp.status_code == 200, "Render health check must work without a login"
    assert resp.get_json()["checks"]["database"]["status"] == "ok"


def test_every_env_var_is_read_by_our_code(bp):
    known = _env_names_read_by_code()
    unknown = sorted({e["key"] for _, e in _env_entries(bp) if "key" in e} - known)
    assert not unknown, f"render.yaml sets env vars no code reads: {unknown}"


def test_env_references_point_at_declared_resources(bp):
    dbs = {d["name"] for d in bp["databases"]}
    groups = {g["name"] for g in bp.get("envVarGroups", [])}
    for owner, e in _env_entries(bp):
        if "fromDatabase" in e:
            assert e["fromDatabase"]["name"] in dbs, owner
            assert e["fromDatabase"]["property"] == "connectionString"
        if "fromGroup" in e:
            assert e["fromGroup"] in groups, owner


def test_secrets_are_sync_false_and_no_secret_values_anywhere(bp):
    for owner, e in _env_entries(bp):
        key = e.get("key", "")
        if SECRET_NAME.search(key):
            assert "value" not in e, f"{owner}: {key} has a literal value"
            assert e.get("sync") is False or "fromDatabase" in e, f"{owner}: {key} must be sync: false"
    text = BLUEPRINT.read_text()
    assert not re.search(r"postgres(ql)?://\w+:[^@\s]+@", text), "no connection string with a password"
    assert not re.search(r"\b(hdbt?|sk|pk)_[A-Za-z0-9]{16,}", text), "no token-like literal"
    for svc in bp["services"]:
        env = _env_for(bp, svc)
        assert "SECRET_KEY" in env and env["SECRET_KEY"].get("sync") is False
        assert "DEV_OWNER_PASSWORD" not in env, "no default-password owner on a public URL"
        assert "ALERT_WEBHOOK_URL" not in env, "outbound alert sends stay off (T3)"


def test_staging_stays_offline_and_jobs_run_only_in_the_worker(bp):
    web = _services(bp, "web")[0]
    for svc in bp["services"]:
        env = {k: str(v.get("value", "")) for k, v in _env_for(bp, svc).items()}
        assert env["APP_ENV"] == "staging"
        assert _bool_value(env["CONNECTOR_ALLOW_NETWORK"]) is False, "no live connector fetch in staging"
        assert env["WORLDDATA_BROWSER_LIVE_FETCH"].strip().lower() not in ("1", "true", "yes", "on")
        assert env["RUN_MIGRATIONS"] == "0", "image entrypoint must not migrate on every start"
        assert env["REQUIRE_DB_ENGINE"] == "postgresql"
        assert env["SIGNUP_MODE"] == "invite"
    web_env = {k: str(v.get("value", "")) for k, v in _env_for(bp, web).items()}
    assert _bool_value(web_env["SCHEDULER_ENABLED"]) is False, "jobs run in the worker only"


def _bool_value(raw):
    """Parse a value exactly like config._bool does."""
    os.environ["_C6_BOOL_PROBE"] = raw
    try:
        return _bool("_C6_BOOL_PROBE", True)
    finally:
        del os.environ["_C6_BOOL_PROBE"]


def _predeploy_env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ENV_FILE", "TEST_DATABASE_URL", "REQUIRE_DB_ENGINE", "DEV_OWNER_PASSWORD",
                                "DATABASE_URL", "WORLDDATA_"))}
    env.update(APP_ENV="staging", SECRET_KEY="c6-offline-test-only", CONNECTOR_ALLOW_NETWORK="false",
               CONNECTOR_RAW_ARCHIVE="false", SEED_ON_DEPLOY="1", LOG_JSON="false",
               DATABASE_URL=f"sqlite:///{tmp_path / 'predeploy.db'}",
               PATH=os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", ""))
    env.update(extra)
    return env


def test_predeploy_script_migrates_and_seeds_twice_offline(tmp_path):
    """The real deploy/predeploy.sh against a throwaway SQLite file, run twice like two deploys."""
    env = _predeploy_env(tmp_path)
    for attempt in (1, 2):
        out = subprocess.run(["sh", str(ROOT / "deploy/predeploy.sh")], env=env, cwd=tmp_path,
                             capture_output=True, text=True, timeout=300)
        assert out.returncode == 0, f"run {attempt}: {out.stdout[-2000:]}{out.stderr[-2000:]}"
        assert "PostGIS step skipped" in out.stdout
        assert "Skipping dev owner" in out.stdout, "staging must not create the default-password owner"
    heads = subprocess.run(["flask", "--app", "wsgi", "db", "current"], env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
    assert "(head)" in heads.stdout, heads.stdout + heads.stderr


def test_predeploy_refuses_a_non_postgres_database_when_required(tmp_path):
    env = _predeploy_env(tmp_path, REQUIRE_DB_ENGINE="postgresql")
    out = subprocess.run(["sh", str(ROOT / "deploy/predeploy.sh")], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode != 0
    assert "REQUIRE_DB_ENGINE=postgresql but DATABASE_URL is sqlite" in out.stderr
    assert not (tmp_path / "predeploy.db").exists(), "nothing ran after the refusal"
