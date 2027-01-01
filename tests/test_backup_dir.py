"""`flask backup`: BACKUP_DIR, mode 600, and --keep pruning only nightly-<utc> files."""
import os
import sqlite3
import stat
from datetime import date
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
    # test-change: backup names use the current UTC year, which is 2027 after the calendar rolled.
    assert new.parent == target and new.name.startswith(f"nightly-{date.today().year}") and new.suffix == ".sqlite"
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


def test_keep_1_never_prunes_the_new_backup_or_a_non_ascii_lookalike(app, tmp_path, monkeypatch):
    """Low 1: \\d matched full width digits, and a future stamp sorted after the new file, so
    --keep 1 deleted the backup it had just written."""
    target = tmp_path / "backups"
    target.mkdir()
    lookalike = "nightly-\uff12\uff10\uff19\uff19\uff10\uff11\uff10\uff11T\uff10\uff10\uff10\uff10\uff10\uff10Z.sqlite"
    arabic = "nightly-\u0669\u0669\u0669\u0669\u0661\u0662\u0663\u0661T\u0660\u0660\u0660\u0660\u0660\u0660Z.dump"
    future, old = "nightly-29991231T235959Z.sqlite", "nightly-20261001T000000Z.sqlite"
    for name in (lookalike, arabic, future, old):
        (target / name).write_text(name)
    assert not backup_mod.NIGHTLY_RE.fullmatch(lookalike) and not backup_mod.NIGHTLY_RE.fullmatch(arabic)
    res = _point_at(app, tmp_path, monkeypatch, target).invoke(
        args=["backup", "--prefix", "nightly", "--keep", "1"])
    assert res.exit_code == 0, res.output
    new = Path(res.output.splitlines()[0])
    assert new.is_file() and backup_mod.NIGHTLY_RE.fullmatch(new.name)
    conn = sqlite3.connect(new)
    assert conn.execute("SELECT body FROM notes").fetchone()[0] == "keep"
    conn.close()
    assert sorted(p.name for p in target.iterdir()) == sorted([lookalike, arabic, new.name])
    assert sorted(res.output.splitlines()[1:]) == sorted(f"pruned {target / n}" for n in (future, old))


def test_keep_counts_the_new_backup_as_newest(tmp_path):
    """prune_nightly: the written file takes one of the N slots; others rank by stamp."""
    names = ["nightly-20261001T000000Z.sqlite", "nightly-20261002T000000Z.sqlite",
             "nightly-29991231T000000Z.dump"]
    for name in names:
        (tmp_path / name).write_text(name)
    written = tmp_path / "nightly-20261003T000000Z.sqlite"
    written.write_text("new")
    doomed = backup_mod.prune_nightly(tmp_path, 2, written=written)
    assert [p.name for p in doomed] == names[:2]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([written.name, names[2]])
    assert backup_mod.prune_nightly(tmp_path, 1, written=tmp_path / ".." / tmp_path.name / written.name) \
        == [tmp_path / names[2]]
    assert [p.name for p in tmp_path.iterdir()] == [written.name]


def test_keep_refuses_dest_and_other_prefixes(app, tmp_path, monkeypatch):
    """--keep prunes only names this command writes itself, in BACKUP_DIR."""
    target = tmp_path / "backups"
    target.mkdir()
    handmade = tmp_path / "elsewhere"
    handmade.mkdir()
    for folder in (target, handmade):
        (folder / "nightly-20261001T000000Z.sqlite").write_text("x")
    runner = _point_at(app, tmp_path, monkeypatch, target)
    res = runner.invoke(args=["backup", "--dest", str(handmade / "copy.sqlite"), "--prefix", "nightly",
                              "--keep", "1"])
    assert res.exit_code != 0 and "--keep works only without --dest" in res.output
    res = runner.invoke(args=["backup", "--keep", "1"])
    assert res.exit_code != 0 and "--keep needs --prefix nightly" in res.output
    assert [p.name for p in handmade.iterdir()] == ["nightly-20261001T000000Z.sqlite"]
    assert [p.name for p in target.iterdir()] == ["nightly-20261001T000000Z.sqlite"]
    res = runner.invoke(args=["backup", "--dest", str(handmade / "copy.sqlite")])
    assert res.exit_code == 0, res.output  # --dest alone still works and prunes nothing
    assert sorted(p.name for p in handmade.iterdir()) == ["copy.sqlite", "nightly-20261001T000000Z.sqlite"]


def test_missing_parent_folders_are_700_under_umask_000(app, tmp_path, monkeypatch):
    target = tmp_path / "a" / "b" / "backups"
    before = stat.S_IMODE(tmp_path.stat().st_mode)  # a folder that already exists is left alone
    old = os.umask(0)
    try:
        res = _point_at(app, tmp_path, monkeypatch, target).invoke(args=["backup"])
    finally:
        os.umask(old)
    assert res.exit_code == 0, res.output
    for folder in (tmp_path / "a", tmp_path / "a" / "b", target):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700, folder
    assert stat.S_IMODE(tmp_path.stat().st_mode) == before
    assert stat.S_IMODE(Path(res.output.strip()).stat().st_mode) == 0o600
