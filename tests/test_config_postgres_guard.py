"""TestingConfig must refuse a Postgres URL that is not a *_test database."""
import pytest

from platform_app import create_app
from platform_app.core.config import assert_safe_test_database_uri


def test_assert_allows_sqlite_and_test_db():
    assert assert_safe_test_database_uri("sqlite://") == "sqlite://"
    assert assert_safe_test_database_uri(
        "postgresql://hello:hello@127.0.0.1:5432/hello_test"
    ).startswith("postgresql+psycopg://")


def test_assert_refuses_dev_postgres_db():
    with pytest.raises(RuntimeError, match="_test"):
        assert_safe_test_database_uri("postgresql://hello:hello@127.0.0.1:5432/hello")


def test_create_app_testing_refuses_override_to_dev_db():
    with pytest.raises(RuntimeError, match="_test"):
        create_app("testing", {
            "SQLALCHEMY_DATABASE_URI": "postgresql://hello:hello@127.0.0.1:5432/hello",
        })


def test_env_file_applies_after_config_was_imported(tmp_path, monkeypatch):
    # This module imported platform_app.core.config at collection, before any ENV_FILE was read.
    target = tmp_path / "late.db"
    profile = tmp_path / ".env.late"
    profile.write_text(f"TEST_DATABASE_URL=sqlite:///{target}\n")
    monkeypatch.setenv("TEST_DATABASE_URL", "sqlite://")  # restored after the test
    monkeypatch.setenv("ENV_FILE", str(profile))
    app = create_app("testing")
    assert app.config["SQLALCHEMY_DATABASE_URI"] == f"sqlite:///{target}"
