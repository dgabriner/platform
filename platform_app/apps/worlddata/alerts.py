"""Thesis signal checker and a series link back to the thesis. Registered by core.alerts."""
from platform_app.apps.worlddata.models.series_link import SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.extensions import db
from platform_app.core.utils import path_for


def series_url(workspace_id: int, series_id: int):
    row = db.session.execute(
        db.select(SeriesLink.thesis_id).where(
            SeriesLink.workspace_id == workspace_id, SeriesLink.series_id == series_id)
        .order_by(SeriesLink.id).limit(1)).first()
    return path_for("worlddata.thesis_detail", item_id=row[0]) if row else None


def check_thesis_signal(rule, today=None) -> dict:
    """Fire when the thesis signal differs from the stored baseline.

    The first look records the baseline and does not notify, including when a signal is
    already set. Later changes notify once per transition (event_key includes a sequence)."""
    thesis = db.session.get(Thesis, rule.subject_id) if rule.subject_id else None
    if thesis is None or thesis.workspace_id != rule.workspace_id:
        return {"state": "no_data", "hits": []}
    signal = (thesis.signal or "").strip()
    if rule.baseline is None:
        return {"state": "baseline", "baseline": signal, "hits": []}
    if signal == rule.baseline:
        return {"state": "clear", "hits": []}
    seq = int(rule.fire_seq or 0) + 1
    old = rule.baseline
    shown_old = old if old else "(empty)"
    shown_new = signal if signal else "(empty)"
    return {
        "state": "hits",
        "baseline": signal,
        "fire_seq": seq,
        "hits": [{
            "event_key": f"thesis:{thesis.id}:{seq}:{old}->{signal}",
            "title": f"Alert: {thesis.title} signal changed"[:200],
            "body": f"{thesis.title} signal changed from {shown_old} to {shown_new}.",
            "url": path_for("worlddata.thesis_detail", item_id=thesis.id),
        }],
    }


def thesis_choices():
    rows = db.session.execute(Thesis.scoped().order_by(Thesis.title).limit(200)).scalars()
    out = [("", "Select a thesis")]
    for thesis in rows:
        label = thesis.title if not thesis.signal else f"{thesis.title} ({thesis.signal})"
        out.append((str(thesis.id), label[:80]))
    return out


def thesis_label(rule) -> str:
    thesis = db.session.get(Thesis, rule.subject_id) if rule.subject_id else None
    if thesis is None or thesis.workspace_id != rule.workspace_id:
        return f"thesis {rule.subject_id}"
    return thesis.title[:80]


def thesis_in_workspace(subject_id, workspace_id: int) -> bool:
    thesis = db.session.get(Thesis, subject_id) if subject_id else None
    return thesis is not None and thesis.workspace_id == workspace_id


CHECKS = {"thesis_signal": check_thesis_signal}
CHOICES = {"thesis_signal": thesis_choices}
LABELS = {"thesis_signal": thesis_label}
VERIFIERS = {"thesis_signal": thesis_in_workspace}
