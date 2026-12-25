"""Research workbench: synchronized series with an as-of date and no look-ahead."""
from datetime import date

from flask import Blueprint, render_template, request

from platform_app.apps.worlddata.workbench import (
    TRANSFORMS, apply_transform, as_points, chart_lines, lag_corr, rolling_corr,
)
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.models import Observation, Series
from platform_app.core.numbers import parse_int
from platform_app.core.ui.chartjson import chart_json

bp = Blueprint("worlddata_lab", __name__, url_prefix="/worlddata/lab")


def _series_choices():
    rows = db.session.execute(
        db.select(Series).order_by(Series.source, Series.external_id).limit(200)
    ).scalars().all()
    return [("", "pick a series")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _load_points(series_id, as_of):
    series = db.session.get(Series, series_id)
    if series is None:
        raise ValueError("series not found")
    rows = db.session.execute(
        db.select(Observation.date, Observation.value)
        .where(Observation.series_id == series.id)
        .order_by(Observation.date)
    ).all()
    return series, as_points(rows, as_of=as_of)


@bp.get("/")
@requires_role("viewer")
def lab_page():
    error = None
    as_of = date.today()
    transform = "level"
    window = 20
    lag = 1
    named = []
    loaded = []
    corr_rows = []
    lag_value = None
    empty_note = None
    try:
        raw_as_of = (request.args.get("as_of") or "").strip()
        if raw_as_of:
            as_of = date.fromisoformat(raw_as_of)
        transform = (request.args.get("transform") or "level").strip()
        if transform not in TRANSFORMS:
            raise ValueError(f"unknown transform {transform!r}")
        raw_window = (request.args.get("window") or "").strip()
        if raw_window:
            window = parse_int(raw_window, field="window", min=1, max=260)
        lag_raw = (request.args.get("lag") or "1").strip()
        if lag_raw:
            lag = parse_int(lag_raw, field="lag", min=0, max=60)
        ids = []
        for key in ("series_a", "series_b"):
            raw = (request.args.get(key) or "").strip()
            if raw:
                if not raw.isdigit():
                    raise ValueError(f"{key} must be a series id")
                ids.append(int(raw))
        if len(ids) == 2 and ids[0] == ids[1]:
            raise ValueError("pick two different series to compare")
        for sid in ids:
            series, points = _load_points(sid, as_of)
            transformed = apply_transform(points, transform, window=window)
            named.append((series.key, transformed))
            loaded.append({
                "series": series, "points": points, "transformed": transformed,
                "units": series.units, "frequency": series.frequency,
            })
        if loaded and all(not row["transformed"] for row in loaded):
            empty_note = (
                f"No transformed points on or before {as_of.isoformat()}. "
                "Year-over-year needs about a year of history before the as-of date."
            )
        if len(loaded) == 2:
            left = loaded[0]["transformed"] or loaded[0]["points"]
            right = loaded[1]["transformed"] or loaded[1]["points"]
            if loaded[0]["transformed"] and loaded[1]["transformed"]:
                corr_rows = rolling_corr(left, right, window=max(window, 2))
                lag_value = lag_corr(left, right, lag=lag)
            elif not empty_note:
                empty_note = "Correlation needs transformed points on both series."
    except (ValueError, TypeError) as exc:
        error = str(exc)
        named, loaded, corr_rows, lag_value = [], [], [], None
    lines = chart_json(chart_lines(named)) if named and any(pts for _, pts in named) else ""
    return render_template(
        "worlddata/lab.html", series_choices=_series_choices(),
        transform_choices=[(t, t) for t in TRANSFORMS],
        filter_as_of=as_of.isoformat(), filter_transform=transform if transform in TRANSFORMS else "level",
        filter_window=window, filter_series_a=request.args.get("series_a") or "",
        filter_series_b=request.args.get("series_b") or "",
        filter_lag=request.args.get("lag") or "1",
        loaded=loaded, chart_payload=lines, error=error, empty_note=empty_note,
        corr_rows=corr_rows[-12:], lag_value=lag_value)
