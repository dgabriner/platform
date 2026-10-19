"""`flask backup`: BACKUP_DIR, mode 600, and --keep pruning only nightly-<utc> files."""
import os
import sqlite3
import stat
from pathlib import Path

from platform_app.core import backup as backup_mod
from platform_app.core.backup import backup_dir, default_backup_path


def _db_file(tmp_path):
    src = tmp_path / "live.db"
    conn = sqlite3.connect(src)
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("INSERT INTO notes (body) VALUES ('keep')")
    conn.commit()
    conn.close()
    return src


def _point_at(app, tmp_path, monkeypatch, backups=None):
    monkeypatch.setattr(backup_mod, "BASE_DIR", str(tmp_path / "code"))  # a stray write lands here
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{_db_file(tmp_path)}"
    app.config["BACKUP_DIR"] = str(backups) if backups else None
    return app.test_cli_runner()


def test_default_dir_is_unchanged_without_backup_dir():
    assert backup_dir(None) == Path(backup_mod.BASE_DIR) / "backups"
    assert default_backup_path("sqlite:////x/y.db").parent == Path(backup_mod.BASE_DIR) / "backups"
    assert default_backup_path("sqlite:////x/y.db").name.startswith("hello-db-")


def test_backup_lands_in_backup_dir_with_mode_600(app, tmp_path, monkeypatch):
    old = os.umask(0o022)  # a permissive umask must not loosen the file
    try:
        target = tmp_path / "platform-data" / "backups"
        res = _point_at(app, tmp_path, monkeypatch, target).invoke(args=["backup"])
    finally:
        os.umask(old)
    assert res.exit_code == 0, res.output
    path = Path(res.output.strip())
    assert path.parent == target and path.name.startswith("hello-db-") and path.suffix == ".sqlite"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert not (tmp_path / "code").exists()
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT body FROM notes").fetchone()[0] == "keep"
    conn.close()


def test_keep_prunes_only_older_nightly_backups(app, tmp_path, monkeypatch):
    target = tmp_path / "backups"
    target.mkdir()
    elsewhere = tmp_path / "elsewhere.sqlite"
    elsewhere.write_text("not mine")
    names = ["nightly-20261001T000000Z.sqlite", "nightly-20261002T000000Z.dump",
             "nightly-20261003T000000Z.sqlite", "hello-db-20261001T000000Z.sqlite",
             "platform-20261001000000-123-before-e7d283bdd7a5.db", "nightly-notes.txt",
             "nightly-20261001T000000Z.sqlite.partial", "Nightly-20261001T000000Z.sqlite"]
    for name in names:
        (target / name).write_text(name)
    (target / "nightly-20261004T000000Z.sqlite").symlink_to(elsewhere)
    (target / "nightly-20261005T000000Z.sqlite").mkdir()
    res = _point_at(app, tmp_path, monkeypatch, target).invoke(
        args=["backup", "--prefix", "nightly", "--keep", "2"])
    assert res.exit_code == 0, res.output
    new = Path(res.output.splitlines()[0])
    assert new.parent == target and new.name.startswith("nightly-2026") and new.suffix == ".sqlite"
    left = sorted(p.name for p in target.iterdir())
    gone = {"nightly-20261001T000000Z.sqlite", "nightly-20261002T000000Z.dump"}
    assert left == sorted((set(names) - gone) | {new.name, "nightly-20261004T000000Z.sqlite",
                                                 "nightly-20261005T000000Z.sqlite"})
    assert elsewhere.read_text() == "not mine"
    assert sorted(line for line in res.output.splitlines() if line.startswith("pruned")) == \
        sorted(f"pruned {target / g}" for g in gone)


def test_keep_zero_and_bad_prefix_are_refused(app, tmp_path, monkeypatch):
    target = tmp_path / "backups"
    target.mkdir()
    (target / "nightly-20261001T000000Z.sqlite").write_text("x")
    runner = _point_at(app, tmp_path, monkeypatch, target)
    res = runner.invoke(args=["backup", "--prefix", "nightly", "--keep", "0"])
    assert res.exit_code != 0 and "--keep must be at least 1" in res.output
    assert [p.name for p in target.iterdir()] == ["nightly-20261001T000000Z.sqlite"]
    res = runner.invoke(args=["backup", "--prefix", "../x"])
    assert res.exit_code != 0 and "--prefix" in res.output
