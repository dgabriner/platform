"""SQLite and Postgres backup and restore.

SQLite uses the sqlite3 backup API so the copy is consistent. Postgres uses
pg_dump and pg_restore in custom format. The database URL goes to those tools
without its password (the password rides in PGPASSWORD in the child environment,
so it is not on the command line or in ps). It is not written into the backup
file name or the app log.

Backup files (and the .partial file while one is written) are mode 600 inside a
mode 700 directory. Restore replaces the configured database: it needs an explicit
yes, and on staging or production it also needs --allow-env naming that
environment. Stop the app first. See docs/backups.md.
"""
import os
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy.engine.url import URL, make_url

from platform_app.core.config import BASE_DIR


class BackupError(RuntimeError):
    pass


def libpq_url(url: str) -> str:
    """pg_dump wants a libpq URL, not the SQLAlchemy psycopg driver prefix."""
    prefix = "postgresql+psycopg://"
    if url.startswith(prefix):
        return "postgresql://" + url[len(prefix):]
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def sqlite_path(url: str) -> Path:
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite"):
        raise BackupError("Not a SQLite database URL.")
    name = parsed.database
    if not name or name == ":memory:":
        raise BackupError("Cannot backup an in-memory SQLite database. Set DATABASE_URL to a file.")
    return Path(name)


def is_postgres(url: str) -> bool:
    return make_url(url).drivername.startswith("postgres")


PROTECTED_ENVS = ("staging", "production")
FILE_MODE = 0o600
DIR_MODE = 0o700


def pg_target(url: str) -> tuple[str, dict]:
    """(libpq URL without the password, extra env with PGPASSWORD when the URL had one)."""
    parsed = make_url(libpq_url(url))
    password = parsed.password
    # URL.set() treats password=None as "leave unchanged", so rebuild the URL without it.
    bare = URL.create("postgresql", username=parsed.username, host=parsed.host, port=parsed.port,
                      database=parsed.database, query=parsed.query).render_as_string(hide_password=False)
    return bare, ({"PGPASSWORD": str(password)} if password is not None else {})


def pg_dump_command(url: str, dest: Path) -> list[str]:
    return ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file", str(dest), pg_target(url)[0]]


def pg_restore_command(url: str, src: Path) -> list[str]:
    return ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-acl",
            "--dbname", pg_target(url)[0], str(src)]


def _make_dirs_private(path: Path) -> None:
    """Create ``path`` and every missing parent as 700, whatever the umask.

    ``mkdir(parents=True)`` makes the parents with the default mode (777 under umask 000),
    so each missing level is made and set to 700 here. Folders that already exist are left
    as they are."""
    missing = []
    current = Path(path)
    while not current.exists() and not current.is_symlink():
        missing.append(current)
        if current.parent == current:
            break
        current = current.parent
    for folder in reversed(missing):
        try:
            folder.mkdir(mode=DIR_MODE)
        except FileExistsError:
            continue  # made by someone else since the check; leave its mode alone
        os.chmod(folder, DIR_MODE)


def private_dir(path: Path) -> Path:
    """Create the backup directory (and any missing parents) as 700, and tighten it if it
    already exists."""
    _make_dirs_private(path)
    os.chmod(path, DIR_MODE)
    return path


def _private_file(path: Path) -> Path:
    """Create an empty 600 file at ``path`` (replacing a stale one) before a tool writes it."""
    if path.exists() or path.is_symlink():
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    os.close(fd)
    return path


def _copy_sqlite(src: Path, dest: Path) -> None:
    if not src.is_file():
        raise BackupError(f"SQLite file is missing: {src}")
    _make_dirs_private(dest.parent)
    partial = _private_file(dest.with_name(dest.name + ".partial"))
    source = sqlite3.connect(f"file:{src.resolve()}?mode=ro", uri=True)
    target = sqlite3.connect(partial)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    os.chmod(partial, FILE_MODE)
    os.replace(partial, dest)


PREFIX_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
# Only files this command wrote with --prefix nightly; a hand named nightly-* file never matches.
# ASCII digits only: \d also matches other scripts' digits (for example full width ones), and
# such a name sorts after every real stamp, so it would look like the newest backup.
NIGHTLY_RE = re.compile(r"nightly-[0-9]{8}T[0-9]{6}Z\.(sqlite|dump)", re.ASCII)


def backup_dir(configured: str | None = None) -> Path:
    """BACKUP_DIR when set, else backups/ in the code folder (the dev default)."""
    return Path(configured) if configured else Path(BASE_DIR) / "backups"


def default_backup_path(url: str, directory: Path | None = None, prefix: str = "hello-db") -> Path:
    if not PREFIX_RE.fullmatch(prefix or ""):
        raise BackupError("--prefix takes lower case letters, digits, _ and - (at most 32).")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ext = "dump" if is_postgres(url) else "sqlite"
    return (directory or backup_dir()) / f"{prefix}-{stamp}.{ext}"


def prune_nightly(directory: Path, keep: int, written: Path | None = None) -> list[Path]:
    """Delete all but the newest ``keep`` nightly-<utc stamp>.sqlite/.dump regular files.

    ``written`` is the file this run just wrote. It is never deleted and always counts as
    the newest of the ``keep``, even when another name sorts after it (a file stamped in the
    future, say), so ``--keep 1`` can never delete the backup it has just made. Nothing else
    in the directory is touched (hello-db-*, update.sh copies, symlinks, .partial files,
    folders, names with non ASCII digits). The others rank by stamp, newest name first."""
    if keep < 1:
        raise BackupError("--keep must be at least 1.")
    directory = Path(directory)
    mine = Path(written).resolve() if written is not None else None
    found = sorted((p for p in directory.iterdir()
                    if NIGHTLY_RE.fullmatch(p.name) and p.is_file() and not p.is_symlink()),
                   reverse=True)
    if mine is not None:
        others = [p for p in found if p.resolve() != mine]
        slots = keep - 1 if len(others) < len(found) else keep
    else:
        others, slots = found, keep
    doomed = sorted(others[slots:])
    for path in doomed:
        path.unlink()
    return doomed


def perform_backup(url: str, dest: Path | None = None) -> Path:
    dest = Path(dest) if dest else default_backup_path(url)
    private_dir(dest.parent)
    if is_postgres(url):
        partial = _private_file(dest.with_name(dest.name + ".partial"))
        try:
            _run(pg_dump_command(url, partial), env=pg_target(url)[1])
        except BackupError:
            partial.unlink(missing_ok=True)
            raise
        os.chmod(partial, FILE_MODE)
        os.replace(partial, dest)
        return dest
    if make_url(url).drivername.startswith("sqlite"):
        _copy_sqlite(sqlite_path(url), dest)
        return dest
    raise BackupError("Backup supports SQLite files and Postgres only.")


def perform_restore(url: str, src, *, yes: bool, env_name: str = "", allow_env: str = "") -> None:
    """Replace the database at ``url`` with ``src``.

    Refuses without ``yes``. On staging or production it also refuses unless ``allow_env``
    names that same environment, so a confirm meant for a laptop cannot hit a deployed DB."""
    if not yes:
        raise BackupError("Refusing to restore without confirmation. Pass --yes "
                          "(make restore needs CONFIRM=yes). Read docs/backups.md.")
    env_name = (env_name or "").strip().lower()
    if env_name in PROTECTED_ENVS and (allow_env or "").strip().lower() != env_name:
        raise BackupError(f"Refusing to restore on {env_name}. Pass --allow-env {env_name} as well "
                          "after reading docs/backups.md.")
    src = Path(src)
    if not src.is_file():
        raise BackupError(f"Backup file is missing: {src}")
    if is_postgres(url):
        _run(pg_restore_command(url, src), env=pg_target(url)[1])
        return
    if make_url(url).drivername.startswith("sqlite"):
        dest = sqlite_path(url)
        _copy_sqlite(src, dest)
        return
    raise BackupError("Restore supports SQLite files and Postgres only.")


def _run(cmd: list[str], env: dict | None = None) -> None:
    child_env = None
    if env:
        child_env = dict(os.environ)
        child_env.update(env)
    try:
        subprocess.run(cmd, check=True, env=child_env)
    except FileNotFoundError as exc:
        raise BackupError(f"{cmd[0]} is not installed.") from exc
    except subprocess.CalledProcessError as exc:
        raise BackupError(f"{cmd[0]} failed with exit code {exc.returncode}.") from exc


@click.command("backup")
@click.option("--dest", default=None,
              help="File to write. Default: BACKUP_DIR (or backups/)/<prefix>-<utc>.sqlite or .dump")
@click.option("--prefix", default="hello-db", show_default=True, help="File name prefix, e.g. nightly.")
@click.option("--keep", type=int, default=None,
              help="With --prefix nightly and no --dest: after the backup, keep only the newest "
                   "N nightly-<utc> files in BACKUP_DIR (the new one always stays).")
@with_appcontext
def backup_cmd(dest, prefix, keep):
    """Write a consistent backup of DATABASE_URL."""
    url = current_app.config["SQLALCHEMY_DATABASE_URI"]
    try:
        if keep is not None:
            if keep < 1:
                raise BackupError("--keep must be at least 1.")
            # --keep prunes only names this command writes itself, in the folder it chose.
            if dest:
                raise BackupError("--keep works only without --dest (it prunes nightly-<utc> "
                                  "files in BACKUP_DIR). Read docs/backups.md.")
            if prefix != "nightly":
                raise BackupError("--keep needs --prefix nightly (it prunes only nightly-<utc> files).")
        if not dest:
            dest = default_backup_path(url, backup_dir(current_app.config.get("BACKUP_DIR")), prefix)
        path = perform_backup(url, dest)
        pruned = prune_nightly(path.parent, keep, written=path) if keep is not None else []
    except BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(path)
    for old in pruned:
        click.echo(f"pruned {old}")


@click.command("restore")
@click.argument("path")
@click.option("--yes", is_flag=True, help="Replace the configured database with this backup.")
@click.option("--allow-env", default="", help="Required on staging or production: the environment name.")
@with_appcontext
def restore_cmd(path, yes, allow_env):
    """Replace DATABASE_URL with a backup. Stop the app first. Requires --yes."""
    try:
        perform_restore(current_app.config["SQLALCHEMY_DATABASE_URI"], path, yes=yes,
                        env_name=current_app.config.get("ENV_NAME", ""), allow_env=allow_env)
    except BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Restored {path}")


def register_cli(app):
    app.cli.add_command(backup_cmd)
    app.cli.add_command(restore_cmd)
