"""Production safe starter data: `flask starter-data [--apps a,b]`.

Each app may define ``starter_data(workspace=None) -> dict`` in its package (like ``seed()``);
``--workspace SLUG`` passes that workspace, otherwise the default workspace is used. It loads only
real content: no fake series, no observations, no example rows, no network. Every row it writes
carries STARTER_LABEL. Running it again over unchanged starter rows adds nothing; rows are
matched by title or name, so a renamed or deleted starter row is added again. Apps run in
registry order (commodities, then worlddata). The app that fails may already have committed some
rows (add_series() commits each new series); a rerun finishes it with no duplicates. See
docs/specs/p0-starter-data.md (What a rerun does).
"""
import re

import click
from flask.cli import with_appcontext

from platform_app.core.extensions import db

STARTER_LABEL = "starter: research note Oct 2026"
# Words that mark dev seed content. Starter text must never contain them.
FORBIDDEN_WORDS = re.compile(r"fake|demo|example|meta\.example", re.IGNORECASE)


class StarterError(click.ClickException):
    pass


def check_clean(*texts) -> None:
    """Refuse (before writing) any starter text that reads like dev seed content."""
    for text in texts:
        if text and FORBIDDEN_WORDS.search(text):
            raise StarterError(f"starter text looks like seed data: {text[:80]!r}")


def label_series(series) -> bool:
    """Put STARTER_LABEL in meta.source_label unless the series already has a label."""
    meta = dict(series.meta or {})
    if meta.get("source_label"):
        return False
    meta["source_label"] = STARTER_LABEL
    series.meta = meta
    return True


def _pick_apps(apps: str | None) -> list:
    from platform_app.core import registry
    enabled = registry.enabled_names()
    with_hook = [n for n in enabled if hasattr(registry.app_package(n), "starter_data")]
    if not apps:
        return with_hook
    names = [n.strip() for n in apps.split(",") if n.strip()]
    for name in names:
        if name not in registry.app_names():
            raise StarterError(f"Unknown app {name!r}.")
        if name not in enabled:
            raise StarterError(f"App {name!r} is not enabled (ENABLED_APPS).")
        if name not in with_hook:
            raise StarterError(f"App {name!r} has no starter data.")
    return names


def _pick_workspace(slug: str | None):
    """The Workspace named by --workspace, or None for the default workspace. Never creates one:
    a typo must not make a new, empty workspace."""
    if slug is None:
        return None
    from platform_app.core.models.workspace import Workspace
    ws = db.session.execute(db.select(Workspace).filter_by(slug=slug.strip())).scalar()
    if ws is None:
        raise StarterError(f"Unknown workspace {slug!r}.")
    return ws


@click.command("starter-data")
@click.option("--apps", default=None, help="Comma list of apps, e.g. worlddata,commodities. Default: every app that has starter data.")
@click.option("--workspace", "workspace_slug", default=None,
              help="Workspace slug to load into, e.g. brokerage. Default: the default workspace.")
@with_appcontext
def starter_data_cmd(apps, workspace_slug):
    """Load real starter content (no fake rows, no observations). Safe to run again."""
    from platform_app.core import registry
    names = _pick_apps(apps)
    ws = _pick_workspace(workspace_slug)
    if not names:
        click.echo("No enabled app has starter data.")
        return
    for name in names:
        hook = registry.app_package(name).starter_data
        counts = hook() if ws is None else hook(workspace=ws)
        db.session.commit()
        summary = " ".join(f"{k}={v}" for k, v in counts.items())
        click.echo(f"starter-data {name}: {summary}" + ("" if ws is None else f" (workspace {ws.slug})"))
