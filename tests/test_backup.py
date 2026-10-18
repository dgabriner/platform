"""Backup and restore for a SQLite file, and the Postgres command shape."""
import sqlite3

import pytest

from platform_app.core.backup import (
    BackupError,
    perform_backup,
    perform_restore,
    pg_dump_command,
    pg_restore_command,
)


def test_sqlite_backup_roundtrip(tmp_path):
    src = tmp_path / "live.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("INSERT INTO notes (body) VALUES ('keep')")
    conn.commit()
    conn.close()
    dest = tmp_path / "backups" / "copy.sqlite"
    written = perform_backup(f"sqlite:///{src}", dest)
    assert written == dest and dest.is_file()
    conn = sqlite3.connect(src)
    conn.execute("DELETE FROM notes")
    conn.commit()
    conn.close()
    with pytest.raises(BackupError):
        perform_restore(f"sqlite:///{src}", dest, yes=False)
    perform_restore(f"sqlite:///{src}", dest, yes=True)
    conn = sqlite3.connect(src)
    assert conn.execute("SELECT body FROM notes").fetchone()[0] == "keep"
    conn.close()


def test_memory_sqlite_is_refused():
    with pytest.raises(BackupError):
        perform_backup("sqlite://")


def test_postgres_commands_do_not_put_the_password_in_the_filename(tmp_path):
    url = "postgresql+psycopg://hello:s3cret@localhost:5432/hello"
    dest = tmp_path / "hello-db-20261009T000000Z.dump"
    dump = pg_dump_command(url, dest)
    assert dump[:5] == ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file"]
    assert dump[-1] == "postgresql://hello@localhost:5432/hello"  # password goes in PGPASSWORD
    assert "s3cret" not in " ".join(dump)
    assert "s3cret" not in dest.name
    restore = pg_restore_command(url, dest)
    assert "--clean" in restore and "--if-exists" in restore and "--no-owner" in restore


def test_postgres_restore_refuses_without_yes(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("pg_restore should not run")

    monkeypatch.setattr("platform_app.core.backup.subprocess.run", fail)
    with pytest.raises(BackupError):
        perform_restore("postgresql://hello:s3cret@localhost/hello", tmp_path / "x.dump", yes=False)
