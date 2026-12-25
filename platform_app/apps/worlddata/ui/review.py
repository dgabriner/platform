"""Evidence review queue: pending reported claims wait for a person."""
from flask import Blueprint, redirect, render_template, url_for

from platform_app.apps.worlddata.models.evidence import REVIEW_STATUSES, Evidence
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import flash_error, flash_ok, form_str, htmx_redirect, require_write

bp = Blueprint("worlddata_review", __name__, url_prefix="/worlddata/review")


@bp.get("/")
@requires_role("viewer")
def review_queue():
    status = "pending"
    rows = db.session.execute(
        Evidence.scoped().where(Evidence.review_status == status)
        .order_by(Evidence.id.desc()).limit(200)
    ).scalars().all()
    return render_template(
        "worlddata/review.html", rows=rows, can_write=require_write(),
        review_statuses=REVIEW_STATUSES)


@bp.post("/<int:item_id>")
@requires_role("member")
def review_evidence(item_id):
    obj = Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")
    try:
        status = form_str("review_status", required=True)
        if status not in REVIEW_STATUSES:
            raise ValueError("invalid review_status")
        note = form_str("review_note", max_len=2000)
        credibility = form_str("credibility")
        if credibility:
            from platform_app.apps.worlddata.models.evidence import CREDIBILITY_LEVELS
            if credibility not in CREDIBILITY_LEVELS:
                raise ValueError("invalid credibility")
            obj.credibility = credibility
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata_review.review_queue"))
    obj.review_status = status
    obj.review_note = note
    db.session.commit()
    flash_ok(f"Marked evidence {status}.")
    return htmx_redirect(url_for("worlddata_review.review_queue"))
