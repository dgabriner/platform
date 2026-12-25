"""Forecast list, create, resolve, and Brier calibration."""
from flask import Blueprint, redirect, render_template, url_for

from platform_app.apps.worlddata.forecasts import mean_brier, parse_probability
from platform_app.apps.worlddata.models.forecast import FORECAST_OUTCOMES, Forecast
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int,
    parse_date, require_write,
)
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("worlddata_forecasts", __name__, url_prefix="/worlddata/forecasts")


def _thesis_choices():
    rows = db.session.execute(Thesis.scoped().order_by(Thesis.title).limit(200)).scalars().all()
    return [("", "pick a thesis")] + [(str(t.id), t.title[:80]) for t in rows]


@bp.get("/")
@requires_role("viewer")
def forecast_list():
    rows = db.session.execute(
        Forecast.scoped().order_by(Forecast.horizon_end, Forecast.id.desc()).limit(200)
    ).scalars().all()
    resolved = [(f.probability, f.outcome) for f in rows]
    return render_template(
        "worlddata/forecasts.html", rows=rows, can_write=require_write(),
        thesis_choices=_thesis_choices(),
        outcome_choices=[(o, o) for o in FORECAST_OUTCOMES],
        brier=mean_brier(resolved))


@bp.post("/")
@requires_role("member")
def create_forecast():
    try:
        thesis_id = optional_int("thesis_id")
        if not thesis_id:
            raise ValueError("thesis is required")
        thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
        prediction = form_str("prediction", required=True, max_len=4000)
        horizon = parse_date("horizon_end", required=True)
        probability = parse_probability(form_str("probability"))
        data = dict(
            thesis_id=thesis.id, prediction=prediction, horizon_end=horizon,
            probability=probability, range_low=optional_float("range_low"),
            range_high=optional_float("range_high"),
            assumptions=form_str("assumptions", max_len=4000),
            invalidation=form_str("invalidation", max_len=4000),
            resolution_criteria=form_str("resolution_criteria", max_len=4000),
            review_on=parse_date("review_on"),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata_forecasts.forecast_list"))
    obj = Forecast(**data, workspace_id=current_workspace_id(), created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Added forecast.")
    return htmx_redirect(url_for("worlddata_forecasts.forecast_list"))


@bp.post("/<int:item_id>/resolve")
@requires_role("member")
def resolve_forecast(item_id):
    obj = Forecast.get_scoped_or_404(item_id, f"Forecast {item_id} not found")
    try:
        outcome = form_str("outcome", required=True)
        if outcome not in FORECAST_OUTCOMES or outcome == "pending":
            raise ValueError("outcome must be hit, miss, or void")
        obj.actual_note = form_str("actual_note", max_len=4000)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata_forecasts.forecast_list"))
    obj.outcome = outcome
    obj.resolved_at = utcnow()
    db.session.commit()
    flash_ok(f"Resolved forecast as {outcome}.")
    return htmx_redirect(url_for("worlddata_forecasts.forecast_list"))
