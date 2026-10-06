"""World Data pages: thesis list and detail; create/edit thesis and claims (W1.3)."""
from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.worlddata.models.claim import CLAIM_EFFECTS, CLAIM_KINDS, Claim
from platform_app.apps.worlddata.models.thesis import THESIS_STATUSES, Thesis
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import flash_error, flash_ok, form_str, htmx_redirect, optional_int, require_write
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("worlddata", __name__, url_prefix="/worlddata")


def _status_choices():
    return [(s, s) for s in THESIS_STATUSES]


def _kind_choices():
    return [(k, k) for k in CLAIM_KINDS]


def _effect_choices():
    return [(e, e) for e in CLAIM_EFFECTS]


def _parse_thesis():
    title = form_str("title", required=True)
    summary = form_str("summary", max_len=8000)
    status = form_str("status") or "active"
    if status not in THESIS_STATUSES:
        raise ValueError("invalid status")
    domain = form_str("domain", max_len=80) or None
    return dict(title=title, summary=summary, status=status, domain=domain)


def _parse_claim():
    text = form_str("text", required=True, max_len=5000)
    kind = form_str("kind") or "claim"
    if kind not in CLAIM_KINDS:
        raise ValueError("invalid kind")
    expected_effect = form_str("expected_effect") or "watch"
    if expected_effect not in CLAIM_EFFECTS:
        raise ValueError("invalid expected_effect")
    sort_order = optional_int("sort_order")
    return dict(text=text, kind=kind, expected_effect=expected_effect, sort_order=sort_order)


@bp.get("/")
@requires_role("viewer")
def home():
    """Thesis list with optional status and domain filters."""
    status = (request.args.get("status") or "").strip()
    domain = (request.args.get("domain") or "").strip()
    stmt = Thesis.scoped().order_by(Thesis.id.desc()).limit(200)
    if status in THESIS_STATUSES:
        stmt = stmt.where(Thesis.status == status)
    if domain:
        stmt = stmt.where(Thesis.domain == domain)
    theses = db.session.execute(stmt).scalars().all()
    all_rows = db.session.execute(Thesis.scoped().order_by(Thesis.domain)).scalars().all()
    domain_opts = sorted({t.domain for t in all_rows if t.domain})
    return render_template(
        "worlddata/home.html", theses=theses, can_write=require_write(),
        status_choices=_status_choices(), filter_status=status, filter_domain=domain,
        domain_opts=domain_opts)


@bp.get("/theses/<int:item_id>")
@requires_role("viewer")
def thesis_detail(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    claims = db.session.execute(
        Claim.scoped().where(Claim.thesis_id == obj.id)
        .order_by(Claim.sort_order.is_(None), Claim.sort_order, Claim.id)).scalars().all()
    claim_rows = [c for c in claims if c.kind == "claim"]
    falsifiers = [c for c in claims if c.kind == "falsifier"]
    return render_template(
        "worlddata/thesis_detail.html", thesis=obj, claims=claim_rows, falsifiers=falsifiers,
        can_write=require_write(), kind_choices=_kind_choices(), effect_choices=_effect_choices())


@bp.post("/theses")
@requires_role("member")
def create_thesis():
    try:
        data = _parse_thesis()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.home"))
    obj = Thesis(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added thesis {obj.title}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.id))


@bp.get("/theses/<int:item_id>/edit")
@requires_role("member")
def edit_thesis_form(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    return render_template("worlddata/edit_thesis.html", item=obj, status_choices=_status_choices())


@bp.post("/theses/<int:item_id>/edit")
@requires_role("member")
def edit_thesis(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    try:
        data = _parse_thesis()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_thesis_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok(f"Updated {obj.title}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.id))


@bp.post("/theses/<int:thesis_id>/claims")
@requires_role("member")
def create_claim(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_claim()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = Claim(**data, thesis_id=thesis.id, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added {obj.kind}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.get("/claims/<int:item_id>/edit")
@requires_role("member")
def edit_claim_form(item_id):
    obj = Claim.get_scoped_or_404(item_id, f"Claim {item_id} not found")
    return render_template("worlddata/edit_claim.html", item=obj, kind_choices=_kind_choices(),
                           effect_choices=_effect_choices())


@bp.post("/claims/<int:item_id>/edit")
@requires_role("member")
def edit_claim(item_id):
    obj = Claim.get_scoped_or_404(item_id, f"Claim {item_id} not found")
    try:
        data = _parse_claim()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_claim_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok("Updated claim.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.thesis_id))
