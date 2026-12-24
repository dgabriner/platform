"""Home dashboard cards. Each enabled app may define ``home_summary(user)``, and
``home_visible(user)`` (user is None when signed out) to hide its card entirely.

Core does not import app modules. It calls the hook on the package the registry
already loaded, then adds watchlists, alerts, and the inbox.
"""
import logging

from flask import url_for
from werkzeug.routing import BuildError

from platform_app.core import registry

log = logging.getLogger(__name__)


def card(app, title, href, metric, detail, *, example=False, empty=False, directory=False):
    """One dashboard card. ``example`` means the metric is fixture or demo seed.

    ``directory`` marks a signed-out card whose metric is the app purpose, not a count.
    """
    return {
        "app": app,
        "title": title,
        "href": href,
        "metric": metric,
        "detail": detail,
        "example": bool(example),
        "empty": bool(empty),
        "directory": bool(directory),
    }


def _endpoint_url(endpoint):
    if not endpoint:
        return "/"
    try:
        return url_for(endpoint)
    except BuildError:
        return "/"


def _directory_card(manifest, signed_in=False):
    if signed_in:
        detail = "Open this app."
    else:
        detail = "Sign in to open this workspace."
    return card(
        manifest.name,
        manifest.title,
        _endpoint_url(manifest.home_endpoint),
        manifest.description or "Open this app after you sign in.",
        detail,
        empty=True,
        directory=True,
    )


def _count(stmt):
    from platform_app.core.extensions import db
    return db.session.execute(
        db.select(db.func.count()).select_from(stmt.subquery())).scalar() or 0


def _watchlists_card():
    from platform_app.core.models import Watchlist
    n = _count(Watchlist.scoped())
    if not n:
        return card("watchlists", "Watchlists", url_for("alerts.watchlists"),
                    "No watchlists yet", "Create one to follow a series.", empty=True)
    noun = "watchlist" if n == 1 else "watchlists"
    return card("watchlists", "Watchlists", url_for("alerts.watchlists"),
                f"{n} {noun}", "Series lists for this workspace.")


def _alerts_card():
    from platform_app.core.models import AlertRule
    n = _count(AlertRule.scoped().where(AlertRule.enabled.is_(True)))
    if not n:
        return card("alerts", "Alerts", url_for("alerts.rules"),
                    "No rules yet", "Add a rule to hear when a series moves.", empty=True)
    noun = "rule" if n == 1 else "rules"
    return card("alerts", "Alerts", url_for("alerts.rules"),
                f"{n} {noun} on", "Firing rules land in the inbox. Nothing is sent outside the app.")


def _inbox_card(user):
    from platform_app.core.notify import unread_count
    from platform_app.core.workspaces import current_workspace_id
    n = unread_count(getattr(user, "id", None), current_workspace_id())
    if not n:
        return card("inbox", "Inbox", url_for("notify.inbox"),
                    "No unread", "You are caught up. Notifications stay in this app.", empty=True)
    noun = "notification" if n == 1 else "notifications"
    return card("inbox", "Inbox", url_for("notify.inbox"),
                f"{n} unread", f"{n} {noun} waiting.")


def _core_cards(user, signed_in):
    if not signed_in:
        return [
            card("watchlists", "Watchlists", url_for("alerts.watchlists"),
                 "Named lists of series in this workspace.",
                 "Sign in to open this list.", empty=True, directory=True),
            card("alerts", "Alerts", url_for("alerts.rules"),
                 "Rules that write to your inbox when a series moves.",
                 "Sign in to open these rules.", empty=True, directory=True),
            card("inbox", "Inbox", url_for("notify.inbox"),
                 "Notifications stay in this app. Nothing is emailed or texted.",
                 "Sign in to open the inbox.", empty=True, directory=True),
        ]
    return [_watchlists_card(), _alerts_card(), _inbox_card(user)]


def home_cards(user):
    """Cards for enabled apps, then watchlists, alerts, and inbox."""
    signed_in = bool(user and getattr(user, "is_authenticated", False))
    cards = []
    from platform_app.core.auth.settings import hidden_apps_for
    hidden = hidden_apps_for(user) if signed_in else set()
    for manifest in registry.manifests(registry.enabled_names()):
        if manifest.name in hidden:  # the user hid this app in Settings (PR #13)
            continue
        pkg = registry.app_package(manifest.name)
        visible = getattr(pkg, "home_visible", None)  # optional: False hides the card entirely
        if callable(visible):
            try:
                shown = visible(user if signed_in else None)
            except Exception:  # a broken check hides that card, never /home
                log.exception("home_visible failed for app %s", manifest.name)
                shown = False
            if not shown:
                continue
        fn = getattr(pkg, "home_summary", None)
        built = None
        if signed_in and callable(fn):
            try:
                built = fn(user)
            except Exception:  # one broken card must not take down /home
                log.exception("home_summary failed for app %s", manifest.name)
                built = None
        cards.append(built if built else _directory_card(manifest, signed_in=signed_in))
    cards.extend(_core_cards(user, signed_in))
    return cards


def home_brief(cards, signed_in):
    """Short next-action list for a signed-in home page. Built from cards already loaded."""
    if not signed_in:
        return []
    by_app = {item["app"]: item for item in cards}
    items = []
    inbox = by_app.get("inbox")
    if inbox:
        items.append({
            "href": inbox["href"],
            "label": inbox["metric"],
            "detail": "Inbox. Notifications stay in this app.",
        })
    alerts = by_app.get("alerts")
    if alerts:
        items.append({
            "href": alerts["href"],
            "label": alerts["metric"],
            "detail": "Alerts write to the inbox. Nothing is sent outside the app.",
        })
    for item in cards:
        if item["app"] in {"watchlists", "alerts", "inbox"}:
            continue
        if item.get("directory"):
            items.append({
                "href": item["href"],
                "label": f"Open {item['title']}",
                "detail": item["detail"],
            })
        elif item.get("empty"):
            items.append({
                "href": item["href"],
                "label": f"Set up {item['title']}",
                "detail": item["detail"],
            })
        if len(items) >= 6:
            break
    return items
