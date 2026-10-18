"""SQLite and Postgres backup and restore.

SQLite uses the sqlite3 backup API so the copy is consistent. Postgres uses
pg_dump and pg_restore in custom format. The database URL is passed only to
those tools. It is not written into the backup file name or the app log.

Restore replaces the configured database. Stop the app first. See docs/backups.md.
"""
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy.engine.url import make_url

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


def pg_dump_command(url: str, dest: Path) -> list[str]:
    return ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file", str(dest), libpq_url(url)]


def pg_restore_command(url: str, src: Path) -> list[str]:
    return ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-acl",
            "--dbname", libpq_url(url), str(src)]


def _copy_sqlite(src: Path, dest: Path) -> None:
    if not src.is_file():
        raise BackupError(f"SQLite file is missing: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    if partial.exists():
        partial.unlink()
    source = sqlite3.connect(f"file:{src.resolve()}?mode=ro", uri=True)
    target = sqlite3.connect(partial)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    os.replace(partial, dest)


def default_backup_path(url: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ext = "dump" if is_postgres(url) else "sqlite"
    return Path(BASE_DIR) / "backups" / f"hello-db-{stamp}.{ext}"


def perform_backup(url: str, dest: Path | None = None) -> Path:
    dest = Path(dest) if dest else default_backup_path(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if is_postgres(url):
        _run(pg_dump_command(url, dest))
        return dest
    if make_url(url).drivername.startswith("sqlite"):
        _copy_sqlite(sqlite_path(url), dest)
        return dest
    raise BackupError("Backup supports SQLite files and Postgres only.")


def perform_restore(url: str, src, *, yes: bool) -> None:
    if not yes:
        raise BackupError("Refusing to restore without confirmation. Pass --yes. Read docs/backups.md.")
    src = Path(src)
    if not src.is_file():
        raise BackupError(f"Backup file is missing: {src}")
    if is_postgres(url):
        _run(pg_restore_command(url, src))
        return
    if make_url(url).drivername.startswith("sqlite"):
        dest = sqlite_path(url)
        _copy_sqlite(src, dest)
        return
    raise BackupError("Restore supports SQLite files and Postgres only.")


def _run(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError as exc:
        raise BackupError(f"{cmd[0]} is not installed.") from exc
    except subprocess.CalledProcessError as exc:
        raise BackupError(f"{cmd[0]} failed with exit code {exc.returncode}.") from exc


@click.command("backup")
@click.option("--dest", default=None, help="File to write. Default: backups/hello-db-<utc>.sqlite or .dump")
@with_appcontext
def backup_cmd(dest):
    """Write a consistent backup of DATABASE_URL."""
    try:
        path = perform_backup(current_app.config["SQLALCHEMY_DATABASE_URI"], dest)
    except BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(path)


@click.command("restore")
@click.argument("path")
@click.option("--yes", is_flag=True, help="Replace the configured database with this backup.")
@with_appcontext
def restore_cmd(path, yes):
    """Replace DATABASE_URL with a backup. Stop the app first. Requires --yes."""
    try:
        perform_restore(current_app.config["SQLALCHEMY_DATABASE_URI"], path, yes=yes)
    except BackupError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Restored {path}")


def register_cli(app):
    app.cli.add_command(backup_cmd)
    app.cli.add_command(restore_cmd)
