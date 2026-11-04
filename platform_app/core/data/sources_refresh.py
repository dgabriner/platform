"""One-shot pull of the free and keyed catalog through the connector client.

``flask data refresh-sources`` ensures each configured catalog row and refreshes
it with ``refresh_series`` (HTTP cache, budget, rate limit, redaction, redirect
guard, and the connector ``max_body_bytes`` cap). Live fetch stays off unless
``CONNECTOR_ALLOW_NETWORK`` is true. Tests replay a recorded transport.

A keyed source with no key is skipped. One failed fetch does not stop the rest.
Running it again upserts the same observations.

Enabled apps may define ``refresh.prepare`` and ``refresh.finish`` (Portfolio
holdings, World Data feeds). This module does not import those apps. Missing
hooks are a no-op.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

from flask import current_app, has_app_context

from platform_app.core.connectors import get_connector
from platform_app.core.connectors.registry import enabled_connectors
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.extensions import db
from platform_app.core.models import Series, SeriesSchedule
from platform_app.core.registry import collect, enabled_names
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.data")


@dataclass(frozen=True)
class LiveSpec:
    source: str
    external_id: str
    label: str
    initial_years: int | None = None  # first pull window when the series has no observations


# Keyless first. Keyed rows are skipped until the env var is set.
CATALOG: tuple[LiveSpec, ...] = (
    LiveSpec("bls", "CUUR0000SA0", "CPI-U all items, U.S. city average", initial_years=10),
    LiveSpec("bls", "LNS14000000", "Unemployment rate, 16 years and over", initial_years=10),
    LiveSpec("pinksheet", "CRUDE_BRENT", "Crude oil, Brent"),
    LiveSpec("pinksheet", "CRUDE_WTI", "Crude oil, WTI"),
    LiveSpec("pinksheet", "NGAS_US", "Natural gas, US"),
    LiveSpec("pinksheet", "WHEAT_US_HRW", "Wheat, US HRW"),
    LiveSpec("pinksheet", "MAIZE", "Maize"),
    LiveSpec("pinksheet", "SOYBEANS", "Soybeans"),
    LiveSpec("pinksheet", "SUGAR_WLD", "Sugar, world"),
    LiveSpec("pinksheet", "COCOA", "Cocoa"),
    LiveSpec("pinksheet", "COPPER", "Copper"),
    LiveSpec("fred", "DGS10", "10-year Treasury yield"),
    LiveSpec("fred", "FEDFUNDS", "Federal funds rate"),
    LiveSpec("fred", "DCOILWTICO", "WTI crude oil"),
    LiveSpec("fred", "DCOILBRENTEU", "Brent crude oil"),
    LiveSpec("fred", "T10YIE", "10-year breakeven inflation"),
    LiveSpec("fred", "UNRATE", "Unemployment rate"),
    LiveSpec("fred", "CPIAUCSL", "CPI all items"),
    LiveSpec("eia", "PET.EMM_EPM0_PTE_NUS_DPG.W", "US regular gasoline, weekly"),
    LiveSpec(
        "usda",
        "commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY",
        "Corn price received, US",
    ),
)


def _configured(source: str) -> tuple[bool, str]:
    connector = get_connector(source)
    if connector.is_configured():
        return True, ""
    return False, connector.not_configured_message()


NETWORK_OFF = "network off (CONNECTOR_ALLOW_NETWORK=false), not fetched"


def _network_off() -> bool:
    """True when no fetch can happen: no test transport and live network disabled."""
    if not has_app_context():
        return False
    if current_app.extensions.get("connector_transport") is not None:
        return False
    return not current_app.config.get("CONNECTOR_ALLOW_NETWORK", False)


def _runnable(source: str) -> tuple[bool, str]:
    ok, reason = _configured(source)
    if ok and _network_off():
        return False, NETWORK_OFF
    return ok, reason


def plan_catalog() -> list[dict]:
    """What a refresh would do with the catalog, without fetching. Keys are never included."""
    rows = []
    for spec in CATALOG:
        ok, reason = _configured(spec.source)
        rows.append({
            "source": spec.source,
            "external_id": spec.external_id,
            "key": f"{spec.source}:{spec.external_id}",
            "action": "refresh" if ok else "skip",
            "reason": reason,
        })
    return rows


def _since_floor(spec: LiveSpec) -> date | None:
    if not spec.initial_years:
        return None
    year = utcnow().year - spec.initial_years + 1
    return date(year, 1, 1)


def _enabled_schedule_series():
    return db.session.execute(
        db.select(Series).join(SeriesSchedule, SeriesSchedule.series_id == Series.id)
        .where(SeriesSchedule.enabled.is_(True))
        .order_by(Series.id)
    ).scalars().all()


def _targets(only: list[tuple[str, str]] | None):
    """(series, since_floor, label) for this run. Skipped catalog rows are returned separately."""
    skipped, specs = [], []
    if only is None:
        for spec in CATALOG:
            ok, reason = _runnable(spec.source)
            if not ok:
                skipped.append({"key": f"{spec.source}:{spec.external_id}", "reason": reason})
                continue
            specs.append(spec)
    else:
        by_key = {(s.source, s.external_id): s for s in CATALOG}
        for source, external_id in only:
            spec = by_key.get((source, external_id)) or LiveSpec(source, external_id, external_id)
            ok, reason = _runnable(spec.source)
            if not ok:
                skipped.append({"key": f"{spec.source}:{spec.external_id}", "reason": reason})
                continue
            specs.append(spec)

    chosen, seen = [], set()
    for spec in specs:
        series, _created, _note = add_series(spec.source, spec.external_id, fetch_metadata=False)
        seen.add(series.id)
        chosen.append((series, _since_floor(spec), spec.label))

    if only is None:
        for series in _enabled_schedule_series():
            if series.id in seen or series.source == "fake":
                continue
            ok, reason = _runnable(series.source)
            if not ok:
                skipped.append({"key": series.key, "reason": reason})
                continue
            seen.add(series.id)
            chosen.append((series, None, ""))
        # Tiingo rows an app prepare hook just added. Core does not create holdings.
        if _runnable("tiingo")[0]:
            extra = db.session.execute(
                db.select(Series).filter_by(source="tiingo").order_by(Series.id)).scalars().all()
            for series in extra:
                if series.id not in seen:
                    seen.add(series.id)
                    chosen.append((series, None, ""))
    return chosen, skipped


def _apply_label(series, label: str) -> None:
    if not label:
        return
    title = series.title or ""
    if title in ("", series.external_id) or "demo fixture" in title.lower():
        series.title = label[:500]
        db.session.commit()


def _safe_error(exc: Exception, source: str | None = None) -> str:
    """Exception text with API keys hidden. With no source (an app hook), every
    connector's key is redacted, since a hook may call any of them."""
    text = f"{type(exc).__name__}: {exc}"
    names = [source] if source else sorted(enabled_connectors())
    for name in names:
        try:
            text = get_connector(name).redact(text)
        except Exception:  # noqa: BLE001 - redaction must never hide the original failure
            continue
    return text


def _run_hooks(attr: str) -> list:
    if not has_app_context():
        return []
    out = []
    for fn in collect("refresh", attr, enabled_names()):
        try:
            out.append(fn())
        except Exception as exc:  # noqa: BLE001 - one app hook must not abort the others
            db.session.rollback()
            log.warning("refresh hook failed", extra={"hook": attr, "error": type(exc).__name__})
            out.append({"hook": getattr(fn, "__module__", attr), "error": _safe_error(exc)})
    return out


def _lines(ok_rows, skipped, failed, hook_notes) -> list[str]:
    lines = [
        f"{row['key']} ok fetched={row['fetched']} upserted={row['upserted']} requests={row['requests']}"
        for row in ok_rows
    ]
    lines.extend(f"{row['key']} skipped: {row['reason']}" for row in skipped)
    lines.extend(f"{row['key']} failed: {row['error']}" for row in failed)
    for note in hook_notes:
        if isinstance(note, dict) and note.get("feeds") is not None:
            lines.append(
                f"feeds: {note['feeds']} polled, added {note.get('added', 0)}, errors {note.get('errors', 0)}"
            )
        elif isinstance(note, dict) and note.get("error"):
            lines.append(f"hook failed: {note['error']}")
    summary = f"refresh-sources: {len(ok_rows)} ok, {len(skipped)} skipped, {len(failed)} failed"
    lines.append(summary)
    log.info(summary)
    return lines


def refresh_enabled_sources(*, only: list[tuple[str, str]] | None = None, hooks: bool = True) -> dict:
    """Pull configured sources. Returns a report. Does not raise for a single fetch failure."""
    prepare_notes = _run_hooks("prepare") if hooks and only is None else []
    chosen, skipped = _targets(only)
    ok_rows, failed = [], []
    for series, since_floor, label in chosen:
        try:
            run = refresh_series(series, trigger="refresh", since_floor=since_floor)
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            failed.append({"key": series.key, "error": _safe_error(exc, series.source)})
            log.warning("refresh failed", extra={"series": series.key, "error": type(exc).__name__})
            continue
        if run.status == "ok":
            _apply_label(series, label)
            ok_rows.append({
                "key": series.key, "fetched": run.rows_fetched, "upserted": run.rows_upserted,
                "requests": run.http_requests,
            })
            log.info("refresh ok", extra={"series": series.key, "upserted": run.rows_upserted})
        else:
            failed.append({"key": series.key, "error": run.error or run.status, "status": run.status})
            log.warning("refresh failed", extra={"series": series.key, "status": run.status})
    finish_notes = _run_hooks("finish") if hooks and only is None else []
    hook_notes = prepare_notes + finish_notes
    lines = _lines(ok_rows, skipped, failed, hook_notes)
    return {
        "ok": ok_rows, "skipped": skipped, "failed": failed, "hooks": hook_notes,
        "lines": lines, "summary": lines[-1],
    }
