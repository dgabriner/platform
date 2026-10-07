"""Deterministic weekly movers summary for Commodities (C4).

No LLM call. `render_weekly_summary_text` is the seam where an AI client can plug in later:
pass a callable as `ai_client` that accepts the payload dict and returns a string. When
`ai_client` is None (the default), the deterministic renderer is used. Do not add core/ai here.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from platform_app.core.extensions import db


def _pct(old: float, new: float) -> float | None:
    if old is None or new is None or old == 0:
        return None
    return round(100.0 * (new - old) / old, 2)


def build_weekly_movers_payload(workspace_id: int, *, as_of: date | None = None,
                                 window_days: int = 7) -> dict:
    """Structured weekly movers for one workspace. Pure data; safe for an AI client later."""
    from platform_app.apps.commodities.models.commodity import Commodity
    from platform_app.core.models import AlertEvent, Observation

    as_of = as_of or date.today()
    start = as_of - timedelta(days=window_days)
    rows = db.session.execute(
        db.select(Commodity).where(
            Commodity.workspace_id == workspace_id,
            Commodity.watching.is_(True),
            Commodity.series_id.is_not(None),
        ).order_by(Commodity.name)
    ).scalars().all()

    movers = []
    for c in rows:
        latest = db.session.execute(
            db.select(Observation).filter_by(series_id=c.series_id)
            .where(Observation.date <= as_of)
            .order_by(Observation.date.desc()).limit(1)
        ).scalar()
        base = db.session.execute(
            db.select(Observation).filter_by(series_id=c.series_id)
            .where(Observation.date <= start)
            .order_by(Observation.date.desc()).limit(1)
        ).scalar()
        if latest is None:
            continue
        change = _pct(base.value if base else None, latest.value)
        movers.append({
            "commodity_id": c.id,
            "name": c.name,
            "category": c.category,
            "series_id": c.series_id,
            "latest": latest.value,
            "latest_date": latest.date.isoformat(),
            "base": None if base is None else base.value,
            "base_date": None if base is None else base.date.isoformat(),
            "change_pct": change,
        })
    movers.sort(key=lambda m: abs(m["change_pct"] or 0.0), reverse=True)

    from datetime import datetime, time
    from platform_app.core.utils import utcnow
    # Window is [start day 00:00, day after as_of 00:00), so a summary for a past as_of never
    # counts later alerts. Compare in the same form as AlertEvent.created_at (utcnow).
    tz = utcnow().tzinfo
    start_dt = datetime.combine(start, time.min, tzinfo=tz)
    end_dt = datetime.combine(as_of + timedelta(days=1), time.min, tzinfo=tz)
    alerts = db.session.execute(
        db.select(AlertEvent).where(
            AlertEvent.workspace_id == workspace_id,
            AlertEvent.created_at >= start_dt,
            AlertEvent.created_at < end_dt,
        ).order_by(AlertEvent.created_at.desc()).limit(50)
    ).scalars().all()
    alert_rows = [{
        "id": e.id,
        "series_id": e.series_id,
        "observation_date": e.observation_date.isoformat(),
        "value": e.value,
        "message": e.message,
    } for e in alerts]

    from platform_app.apps.commodities import BAKERY_BASKET_CATEGORIES
    basket = [m for m in movers if m["category"] in BAKERY_BASKET_CATEGORIES or m["category"] == "bakery"]
    basket_change = None
    if basket:
        pcts = [m["change_pct"] for m in basket if m["change_pct"] is not None]
        basket_change = round(sum(pcts) / len(pcts), 2) if pcts else None

    return {
        "workspace_id": workspace_id,
        "as_of": as_of.isoformat(),
        "window_days": window_days,
        "movers": movers[:20],
        "alerts_fired": alert_rows,
        "basket": {
            "count": len(basket),
            "avg_change_pct": basket_change,
            "names": [m["name"] for m in basket[:12]],
        },
        "ai_deferred": True,
        "ai_note": "Deterministic summary only; pass ai_client to summarize_weekly to use an LLM later.",
    }


def render_weekly_summary_text(payload: dict) -> str:
    """Deterministic plain-text weekly summary from a payload."""
    lines = [
        f"Commodities weekly movers (as of {payload['as_of']}, {payload['window_days']}d window)",
        "",
    ]
    top = payload.get("movers") or []
    if not top:
        lines.append("No watched commodities with prices in this workspace.")
    else:
        lines.append("Top movers:")
        for m in top[:10]:
            pct = m["change_pct"]
            pct_s = "n/a" if pct is None else f"{pct:+.2f}%"
            lines.append(f"  - {m['name']}: {m['latest']:g} ({pct_s})")
    basket = payload.get("basket") or {}
    lines.append("")
    avg = basket.get("avg_change_pct")
    avg_s = "n/a" if avg is None else f"{avg:+.2f}%"
    lines.append(f"Bakery basket: {basket.get('count', 0)} inputs, avg change {avg_s}")
    alerts = payload.get("alerts_fired") or []
    lines.append(f"Alerts fired in window: {len(alerts)}")
    for a in alerts[:5]:
        lines.append(f"  - {a.get('message', '')[:120]}")
    lines.append("")
    lines.append("(AI narrative deferred: no LLM client configured.)")
    return "\n".join(lines)


def summarize_weekly(workspace_id: int, *, as_of: date | None = None, window_days: int = 7,
                     ai_client: Callable[[dict], str] | None = None) -> dict:
    """Build payload and text. `ai_client`, when set, receives the payload and returns narrative.

    This is the future AI seam. Today ai_client is always None in production paths.
    """
    payload = build_weekly_movers_payload(workspace_id, as_of=as_of, window_days=window_days)
    if ai_client is not None:
        text = ai_client(payload)
        payload = dict(payload)
        payload["ai_deferred"] = False
        payload["summary_text"] = text
        payload["summary_source"] = "ai_client"
    else:
        payload = dict(payload)
        payload["summary_text"] = render_weekly_summary_text(payload)
        payload["summary_source"] = "deterministic"
    return payload
