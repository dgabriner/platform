"""World Data pages: thesis list/detail; claims, series links, evidence (W1.3/W1.4)."""
from datetime import datetime, time

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.worlddata.models.claim import CLAIM_EFFECTS, CLAIM_KINDS, Claim
from platform_app.apps.worlddata.models.evidence import EVIDENCE_SOURCE_TYPES, EVIDENCE_STANCES, Evidence
from platform_app.apps.worlddata.models.series_link import SERIES_LINK_ROLES, SeriesLink
from platform_app.apps.worlddata.models.thesis import THESIS_STATUSES, Thesis
from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("worlddata", __name__, url_prefix="/worlddata")


def _status_choices():
    return [(s, s) for s in THESIS_STATUSES]


def _kind_choices():
    return [(k, k) for k in CLAIM_KINDS]


def _effect_choices():
    return [(e, e) for e in CLAIM_EFFECTS]


def _role_choices():
    return [(r, r) for r in SERIES_LINK_ROLES]


def _stance_choices():
    return [(s, s) for s in EVIDENCE_STANCES]


def _series_choices():
    from platform_app.core.models import Series
    rows = db.session.execute(
        db.select(Series).order_by(Series.source, Series.external_id).limit(200)).scalars()
    return [("", "pick a series")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _claim_choices(thesis_id):
    rows = db.session.execute(
        Claim.scoped().where(Claim.thesis_id == thesis_id)
        .order_by(Claim.sort_order.is_(None), Claim.sort_order, Claim.id)).scalars().all()
    out = [("", "thesis only (no claim)")]
    for c in rows:
        label = f"{c.kind}: {(c.text or '')[:50]}"
        out.append((str(c.id), label))
    return out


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


def _parse_series_link(thesis):
    series_id = optional_int("series_id")
    if not series_id:
        raise ValueError("series is required")
    from platform_app.core.models import Series
    if db.session.get(Series, series_id) is None:
        raise ValueError("series not found")
    role = form_str("role") or "context"
    if role not in SERIES_LINK_ROLES:
        raise ValueError("invalid role")
    claim_id = optional_int("claim_id")
    if claim_id is not None:
        claim = Claim.get_scoped_or_404(claim_id, f"Claim {claim_id} not found")
        if claim.thesis_id != thesis.id:
            raise ValueError("claim does not belong to this thesis")
    return dict(series_id=series_id, role=role, claim_id=claim_id)


def _parse_evidence(thesis):
    title = form_str("title", required=True, max_len=300)
    body = form_str("body", max_len=8000)
    stance = form_str("stance") or "neutral"
    if stance not in EVIDENCE_STANCES:
        raise ValueError("invalid stance")
    source_type = form_str("source_type") or "manual"
    if source_type not in EVIDENCE_SOURCE_TYPES:
        raise ValueError("invalid source_type")
    url = form_str("url", max_len=1000) or None
    observed = parse_date("observed_at")
    observed_at = datetime.combine(observed, time.min) if observed else None
    claim_id = optional_int("claim_id")
    if claim_id is not None:
        claim = Claim.get_scoped_or_404(claim_id, f"Claim {claim_id} not found")
        if claim.thesis_id != thesis.id:
            raise ValueError("claim does not belong to this thesis")
    return dict(title=title, body=body, stance=stance, source_type=source_type,
                url=url, observed_at=observed_at, claim_id=claim_id)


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
    links = db.session.execute(
        SeriesLink.scoped().where(SeriesLink.thesis_id == obj.id)
        .order_by(SeriesLink.id)).scalars().all()
    evidence = db.session.execute(
        Evidence.scoped().where(Evidence.thesis_id == obj.id)
        .order_by(Evidence.observed_at.is_(None), Evidence.observed_at.desc(), Evidence.id.desc())).scalars().all()
    return render_template(
        "worlddata/thesis_detail.html", thesis=obj, claims=claim_rows, falsifiers=falsifiers,
        series_links=links, evidence=evidence, can_write=require_write(),
        kind_choices=_kind_choices(), effect_choices=_effect_choices(),
        role_choices=_role_choices(), stance_choices=_stance_choices(),
        series_choices=_series_choices(), claim_choices=_claim_choices(obj.id))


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


@bp.post("/theses/<int:thesis_id>/series-links")
@requires_role("member")
def create_series_link(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_series_link(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = SeriesLink(**data, thesis_id=thesis.id, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Linked series.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.post("/series-links/<int:item_id>/delete")
@requires_role("member")
def delete_series_link(item_id):
    obj = SeriesLink.get_scoped_or_404(item_id, f"Series link {item_id} not found")
    thesis_id = obj.thesis_id
    db.session.delete(obj)
    db.session.commit()
    flash_ok("Removed series link.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis_id))


@bp.post("/theses/<int:thesis_id>/evidence")
@requires_role("member")
def create_evidence(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_evidence(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = Evidence(**data, thesis_id=thesis.id, workspace_id=current_workspace_id(),
                   created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Added evidence note.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.get("/evidence/<int:item_id>/edit")
@requires_role("member")
def edit_evidence_form(item_id):
    obj = Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")
    return render_template(
        "worlddata/edit_evidence.html", item=obj, stance_choices=_stance_choices(),
        claim_choices=_claim_choices(obj.thesis_id))


@bp.post("/evidence/<int:item_id>/edit")
@requires_role("member")
def edit_evidence(item_id):
    obj = Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")
    thesis = Thesis.get_scoped_or_404(obj.thesis_id, f"Thesis {obj.thesis_id} not found")
    try:
        data = _parse_evidence(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_evidence_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok("Updated evidence.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.thesis_id))
