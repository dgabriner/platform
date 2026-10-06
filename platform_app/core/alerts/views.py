"""Watchlist and alert rule pages (core, every workspace). Viewers read; members and above
create, edit and delete. Every row is fetched through the current workspace (404 otherwise)."""
from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    bool_field, flash_error, flash_ok, form_str, htmx_redirect, is_htmx, optional_float, optional_int,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("alerts", __name__)

KIND_CHOICES = [("above", "Above (at or above X)"), ("below", "Below (at or below X)"),
                ("pct_up", "Up X% over N days"), ("pct_down", "Down X% over N days")]


def series_choices(limit: int = 500):
    from platform_app.core.models import Series
    rows = db.session.execute(db.select(Series).order_by(Series.source, Series.external_id).limit(limit)).scalars()
    return [(str(s.id), f"{s.key} - {s.title}"[:90]) for s in rows]


def _series_or_error(series_id):
    from platform_app.core.models import Series
    if series_id is None or db.session.get(Series, series_id) is None:
        raise ValueError("Pick an existing series")
    return series_id


# --- watchlists -------------------------------------------------------------------------
@bp.get("/watchlists/")
@requires_role("viewer")
def watchlists():
    from platform_app.core.models import Watchlist
    rows = db.session.execute(Watchlist.scoped().order_by(Watchlist.name)).scalars().all()
    return render_template("alerts/watchlists.html", watchlists=rows, can_write=require_write())


@bp.post("/watchlists/")
@requires_role("member")
def watchlist_create():
    from platform_app.core.models import Watchlist
    try:
        name = form_str("name", required=True, max_len=120)
        description = form_str("description", max_len=2000)
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("alerts.watchlists"))
    wl = Watchlist(workspace_id=current_workspace_id(), name=name, description=description,
                   created_by_id=current_user_id())
    db.session.add(wl)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash_error(f"A watchlist named {name!r} already exists in this workspace.")
        return redirect(url_for("alerts.watchlists"))
    flash_ok(f"Created watchlist {wl.name}.")
    return htmx_redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))


@bp.get("/watchlists/<int:watchlist_id>")
@requires_role("viewer")
def watchlist_detail(watchlist_id):
    from platform_app.core.alerts.rules import latest_point
    from platform_app.core.models import Watchlist
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    rows = [{"item": it, "latest": latest_point(it.series_id)} for it in wl.items]
    return render_template("alerts/watchlist_detail.html", wl=wl, rows=rows, can_write=require_write(),
                           series_choices=series_choices())


@bp.get("/watchlists/<int:watchlist_id>/edit")
@requires_role("member")
def watchlist_edit_form(watchlist_id):
    from platform_app.core.models import Watchlist
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    return render_template("alerts/watchlist_edit.html", wl=wl)


@bp.post("/watchlists/<int:watchlist_id>/edit")
@requires_role("member")
def watchlist_edit(watchlist_id):
    from platform_app.core.models import Watchlist
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    try:
        wl.name = form_str("name", required=True, max_len=120)
        wl.description = form_str("description", max_len=2000)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash_error(str(exc))
        return redirect(url_for("alerts.watchlist_edit_form", watchlist_id=watchlist_id))
    except IntegrityError:
        db.session.rollback()
        flash_error("Another watchlist in this workspace has that name.")
        return redirect(url_for("alerts.watchlist_edit_form", watchlist_id=watchlist_id))
    flash_ok(f"Updated watchlist {wl.name}.")
    return htmx_redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))


@bp.post("/watchlists/<int:watchlist_id>/delete")
@requires_role("member")
def watchlist_delete(watchlist_id):
    from platform_app.core.models import Watchlist
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    name = wl.name
    db.session.delete(wl)
    db.session.commit()
    flash_ok(f"Deleted watchlist {name}.")
    if is_htmx():
        return "", 200
    return redirect(url_for("alerts.watchlists"))


@bp.post("/watchlists/<int:watchlist_id>/items")
@requires_role("member")
def watchlist_add_item(watchlist_id):
    from platform_app.core.models import Watchlist, WatchlistItem
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    try:
        series_id = _series_or_error(optional_int("series_id"))
        note = form_str("note", max_len=500)
    except ValueError as exc:
        flash_error("Pick an existing series" if "series" not in str(exc) else str(exc))
        return redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))
    db.session.add(WatchlistItem(workspace_id=wl.workspace_id, watchlist_id=wl.id, series_id=series_id, note=note))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash_error("That series is already on this watchlist.")
        return redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))
    flash_ok("Added series to the watchlist.")
    return htmx_redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))


@bp.post("/watchlists/<int:watchlist_id>/items/<int:item_id>/delete")
@requires_role("member")
def watchlist_remove_item(watchlist_id, item_id):
    from platform_app.core.models import Watchlist, WatchlistItem
    wl = Watchlist.get_scoped_or_404(watchlist_id, f"Watchlist {watchlist_id} not found")
    it = WatchlistItem.get_scoped_or_404(item_id, f"Item {item_id} not found")
    if it.watchlist_id != wl.id:
        from flask import abort
        abort(404, description=f"Item {item_id} not found")
    db.session.delete(it)
    db.session.commit()
    if is_htmx():
        return "", 200
    flash_ok("Removed series from the watchlist.")
    return redirect(url_for("alerts.watchlist_detail", watchlist_id=wl.id))


# --- alert rules ------------------------------------------------------------------------
def _parse_rule_form():
    from platform_app.core.alerts.rules import validate_rule
    name = form_str("name", max_len=200) or ""
    series_id = _series_or_error(optional_int("series_id"))
    kind, threshold, window_days = validate_rule(request.form.get("kind", ""), optional_float("threshold"),
                                                 optional_int("window_days"))
    return dict(name=name, series_id=series_id, kind=kind, threshold=threshold, window_days=window_days,
                enabled=bool_field("enabled"))


def _rule_or_404(rule_id):
    from platform_app.core.models import AlertRule
    return AlertRule.get_scoped_or_404(rule_id, f"Alert rule {rule_id} not found")


def _refuse_managed(rule):
    if rule.is_managed:
        flash_error(f"This rule is managed by {rule.managed_by}: change its threshold there. "
                    "You can still turn it on or off here.")
        return redirect(url_for("alerts.rules"))
    return None


@bp.get("/alerts/")
@requires_role("viewer")
def rules():
    from platform_app.core.models import AlertEvent, AlertRule
    rows = db.session.execute(AlertRule.scoped().order_by(AlertRule.id)).scalars().all()
    events = db.session.execute(AlertEvent.scoped().order_by(AlertEvent.id.desc()).limit(50)).scalars().all()
    return render_template("alerts/rules.html", rules=rows, events=events, can_write=require_write(),
                           series_choices=series_choices(), kind_choices=KIND_CHOICES)


@bp.post("/alerts/")
@requires_role("member")
def rule_create():
    from platform_app.core.models import AlertRule
    try:
        data = _parse_rule_form()
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("alerts.rules"))
    data["enabled"] = True   # new rules start enabled; turn them off from the list
    rule = AlertRule(workspace_id=current_workspace_id(), created_by_id=current_user_id(), **data)
    db.session.add(rule)
    db.session.commit()
    flash_ok(f"Added alert rule: {rule}.")
    return htmx_redirect(url_for("alerts.rules"))


@bp.get("/alerts/<int:rule_id>/edit")
@requires_role("member")
def rule_edit_form(rule_id):
    rule = _rule_or_404(rule_id)
    refused = _refuse_managed(rule)
    if refused:
        return refused
    return render_template("alerts/rule_edit.html", rule=rule, series_choices=series_choices(),
                           kind_choices=KIND_CHOICES)


@bp.post("/alerts/<int:rule_id>/edit")
@requires_role("member")
def rule_edit(rule_id):
    rule = _rule_or_404(rule_id)
    refused = _refuse_managed(rule)
    if refused:
        return refused
    try:
        data = _parse_rule_form()
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("alerts.rule_edit_form", rule_id=rule_id))
    if (data["series_id"], data["kind"], data["threshold"], data["window_days"]) != (
            rule.series_id, rule.kind, rule.threshold, rule.window_days):
        rule.armed = True   # a new condition starts armed
    for k, v in data.items():
        setattr(rule, k, v)
    db.session.commit()
    flash_ok(f"Updated alert rule: {rule}.")
    return htmx_redirect(url_for("alerts.rules"))


@bp.post("/alerts/<int:rule_id>/toggle")
@requires_role("member")
def rule_toggle(rule_id):
    rule = _rule_or_404(rule_id)
    rule.enabled = not rule.enabled
    db.session.commit()
    flash_ok(f"Alert rule {'enabled' if rule.enabled else 'disabled'}: {rule}.")
    return htmx_redirect(url_for("alerts.rules"))


@bp.post("/alerts/<int:rule_id>/delete")
@requires_role("member")
def rule_delete(rule_id):
    rule = _rule_or_404(rule_id)
    refused = _refuse_managed(rule)
    if refused:
        return refused
    db.session.delete(rule)
    db.session.commit()
    flash_ok("Deleted alert rule.")
    if is_htmx():
        return "", 200
    return redirect(url_for("alerts.rules"))
