"""Workbench, profiles, sources, materials, findings and saved searches."""
from datetime import date

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.opportunities.ingest import OFFICIAL_CATALOG, ingest_source
from platform_app.apps.opportunities.models.category import Category
from platform_app.apps.opportunities.models.communication import Communication
from platform_app.apps.opportunities.models.finding import Finding
from platform_app.apps.opportunities.models.followup import FollowUp
from platform_app.apps.opportunities.models.material import Material
from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.models.profile import Profile, ProfileFact
from platform_app.apps.opportunities.models.saved_search import SavedSearch
from platform_app.apps.opportunities.models.score_weight import WEIGHT_FIELDS, ScoreWeight
from platform_app.apps.opportunities.models.source import Source
from platform_app.apps.opportunities.models.work_item import WorkItem
from platform_app.apps.opportunities.qualify import DEFAULT_WEIGHTS
from platform_app.apps.opportunities.research import apply_finding, research_opportunity, review_finding
from platform_app.apps.opportunities.rules import (
    ELIGIBILITY,
    FACT_CONFIDENCE,
    KIND_LABELS,
    KINDS,
    PROFILE_KINDS,
    SOURCE_KINDS,
    STATUSES,
    WORK_KINDS,
    check_choice,
    check_source_url,
    join_categories,
    split_categories,
)
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import flash_error, flash_ok, form_str, htmx_redirect, parse_date, require_write
from platform_app.core.workspaces import current_role, current_workspace_id, role_at_least

bp = Blueprint("opportunities_engine", __name__, url_prefix="/opportunities")


def _opp(item_id):
    return Opportunity.get_scoped_or_404(item_id, f"Opportunity {item_id} not found")


@bp.post("/<int:item_id>/status")
@requires_role("member")
def update_status(item_id):
    obj = _opp(item_id)
    try:
        obj.status = check_choice(form_str("status") or obj.status, STATUSES, "status")
        if "eligibility" in request.form:
            obj.eligibility = check_choice(form_str("eligibility") or "unknown", ELIGIBILITY, "eligibility")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=item_id))
    db.session.commit()
    flash_ok("Updated status.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/qualify")
@requires_role("member")
def save_qualify(item_id):
    from platform_app.apps.opportunities.views import _parse
    obj = _opp(item_id)
    try:
        data = _parse()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=item_id))
    for key, value in data.items():
        setattr(obj, key, value)
    db.session.commit()
    flash_ok("Saved qualification inputs.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/work-items")
@requires_role("member")
def add_work_item(item_id):
    obj = _opp(item_id)
    try:
        item = WorkItem(
            workspace_id=current_workspace_id(),
            opportunity_id=obj.id,
            kind=check_choice(form_str("kind") or "checklist", WORK_KINDS, "work item kind"),
            title=form_str("title", required=True, max_len=200),
            body=form_str("body", max_len=5000),
            due_on=parse_date("due_on"),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=item_id))
    db.session.add(item)
    db.session.commit()
    flash_ok("Added work item.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/work-items/<int:work_id>/done")
@requires_role("member")
def complete_work_item(item_id, work_id):
    _opp(item_id)
    item = WorkItem.get_scoped_or_404(work_id, "Work item not found")
    if item.opportunity_id != item_id:
        flash_error("Work item not found")
        return redirect(url_for("opportunities.detail", item_id=item_id))
    item.status = "done"
    db.session.commit()
    flash_ok("Marked done.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/communications")
@requires_role("member")
def add_communication(item_id):
    """Store a local note. Never sends email, SMS or any outside message."""
    obj = _opp(item_id)
    try:
        row = Communication(
            workspace_id=current_workspace_id(),
            opportunity_id=obj.id,
            happened_on=parse_date("happened_on") or date.today(),
            channel=form_str("channel", max_len=40) or "note",
            direction="note",
            summary=form_str("summary", required=True, max_len=5000),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=item_id))
    db.session.add(row)
    db.session.commit()
    flash_ok("Logged communication. Nothing was sent.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/followups")
@requires_role("member")
def add_followup(item_id):
    obj = _opp(item_id)
    try:
        due = parse_date("due_on", required=True)
        row = FollowUp(
            workspace_id=current_workspace_id(),
            opportunity_id=obj.id,
            due_on=due,
            note=form_str("note", max_len=400),
        )
        obj.follow_up_on = due
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=item_id))
    db.session.add(row)
    db.session.commit()
    flash_ok("Scheduled follow-up.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/copy-material")
@requires_role("member")
def copy_material(item_id):
    obj = _opp(item_id)
    material_id = request.form.get("material_id")
    material = Material.get_scoped_or_404(int(material_id), "Material not found") if material_id else None
    if material is None or not material.approved:
        flash_error("Choose approved material to copy.")
        return redirect(url_for("opportunities.detail", item_id=item_id))
    db.session.add(WorkItem(
        workspace_id=current_workspace_id(),
        opportunity_id=obj.id,
        kind="draft",
        title=f"Draft from {material.title}"[:200],
        body=material.body,
        status="open",
    ))
    db.session.commit()
    flash_ok("Copied approved material into a draft. Nothing was submitted.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.post("/<int:item_id>/research")
@requires_role("member")
def run_research(item_id):
    obj = _opp(item_id)
    research_opportunity(obj, commit=True)
    flash_ok("Research findings are pending review. The opportunity record was not changed.")
    return htmx_redirect(url_for("opportunities.detail", item_id=item_id))


@bp.get("/profiles")
@requires_role("viewer")
def profiles():
    rows = db.session.execute(Profile.scoped().order_by(Profile.name).limit(100)).scalars().all()
    reveal = role_at_least(current_role(), "member")
    return render_template(
        "opportunities/profiles.html", rows=rows, can_write=require_write(),
        reveal_sensitive=reveal, profile_kinds=PROFILE_KINDS, fact_confidence=FACT_CONFIDENCE,
    )


@bp.post("/profiles")
@requires_role("member")
def create_profile():
    try:
        row = Profile(
            workspace_id=current_workspace_id(),
            name=form_str("name", required=True),
            kind=check_choice(form_str("kind") or "business", PROFILE_KINDS, "profile kind"),
            summary=form_str("summary", max_len=5000),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities_engine.profiles"))
    db.session.add(row)
    db.session.commit()
    flash_ok("Added profile.")
    return htmx_redirect(url_for("opportunities_engine.profiles"))


@bp.post("/profiles/<int:profile_id>/facts")
@requires_role("member")
def add_fact(profile_id):
    profile = Profile.get_scoped_or_404(profile_id, "Profile not found")
    try:
        fact = ProfileFact(
            workspace_id=current_workspace_id(),
            profile_id=profile.id,
            key=form_str("key", required=True, max_len=120),
            value=form_str("value", required=True, max_len=5000),
            confidence=check_choice(form_str("confidence") or "confirmed", FACT_CONFIDENCE, "fact confidence"),
            sensitive=request.form.get("sensitive") in {"1", "true", "on", "yes"},
            source=form_str("source", max_len=200),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities_engine.profiles"))
    db.session.add(fact)
    db.session.commit()
    flash_ok("Added fact.")
    return htmx_redirect(url_for("opportunities_engine.profiles"))


@bp.get("/sources")
@requires_role("viewer")
def sources():
    rows = db.session.execute(Source.scoped().order_by(Source.name).limit(100)).scalars().all()
    return render_template(
        "opportunities/sources.html", rows=rows, can_write=require_write(),
        source_kinds=SOURCE_KINDS, catalog=OFFICIAL_CATALOG,
    )


@bp.post("/sources")
@requires_role("member")
def create_source():
    try:
        row = Source(
            workspace_id=current_workspace_id(),
            name=form_str("name", required=True),
            kind=check_choice(form_str("kind") or "manual", SOURCE_KINDS, "source kind"),
            url=check_source_url(form_str("url", max_len=1000)),
            enabled=True,
            is_demo=request.form.get("is_demo") in {"1", "true", "on", "yes"},
            license_note=form_str("license_note", max_len=400),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities_engine.sources"))
    db.session.add(row)
    db.session.commit()
    flash_ok("Added source. Live fetch stays off unless network is enabled.")
    return htmx_redirect(url_for("opportunities_engine.sources"))


@bp.post("/sources/<int:source_id>/ingest")
@requires_role("member")
def ingest(source_id):
    source = Source.get_scoped_or_404(source_id, "Source not found")
    out = ingest_source(source, commit=True, force=True)
    if out.get("error"):
        flash_error(out["error"])
    else:
        flash_ok(f"Ingest complete: {out.get('added', 0)} added.")
    return htmx_redirect(url_for("opportunities_engine.sources"))


@bp.get("/materials")
@requires_role("viewer")
def materials():
    rows = db.session.execute(Material.scoped().order_by(Material.title).limit(100)).scalars().all()
    return render_template("opportunities/materials.html", rows=rows, can_write=require_write())


@bp.post("/materials")
@requires_role("member")
def create_material():
    try:
        row = Material(
            workspace_id=current_workspace_id(),
            title=form_str("title", required=True),
            body=form_str("body", required=True, max_len=5000),
            approved=request.form.get("approved") in {"1", "true", "on", "yes"},
            tags=form_str("tags", max_len=200),
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities_engine.materials"))
    db.session.add(row)
    db.session.commit()
    flash_ok("Saved material. Approval is required before reuse.")
    return htmx_redirect(url_for("opportunities_engine.materials"))


@bp.get("/findings")
@requires_role("viewer")
def findings():
    rows = db.session.execute(
        Finding.scoped().order_by(Finding.id.desc()).limit(100)
    ).scalars().all()
    return render_template("opportunities/findings.html", rows=rows, can_write=require_write())


@bp.post("/findings/<int:finding_id>/review")
@requires_role("member")
def review(finding_id):
    finding = Finding.get_scoped_or_404(finding_id, "Finding not found")
    try:
        review_finding(finding, form_str("decision") or "")
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities_engine.findings"))
    db.session.commit()
    flash_ok("Review saved. The opportunity was not changed.")
    nxt = url_for("opportunities.detail", item_id=finding.opportunity_id) if finding.opportunity_id else url_for("opportunities_engine.findings")
    return htmx_redirect(nxt)


@bp.post("/findings/<int:finding_id>/apply")
@requires_role("member")
def apply(finding_id):
    finding = Finding.get_scoped_or_404(finding_id, "Finding not found")
    if not finding.opportunity_id:
        flash_error("Finding is not linked to an opportunity")
        return redirect(url_for("opportunities_engine.findings"))
    row = _opp(finding.opportunity_id)
    try:
        apply_finding(finding, row)
    except ValueError as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.detail", item_id=row.id))
    db.session.commit()
    flash_ok("Applied the accepted finding. Nothing was submitted.")
    return htmx_redirect(url_for("opportunities.detail", item_id=row.id))


@bp.post("/saved-searches")
@requires_role("member")
def save_search():
    try:
        kinds = form_str("kinds", max_len=400)
        row = SavedSearch(
            workspace_id=current_workspace_id(),
            name=form_str("name", required=True, max_len=120),
            view_key=form_str("view_key", max_len=40),
            query=form_str("query", max_len=200),
            kinds=join_categories(split_categories(kinds)) if kinds else None,
        )
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home"))
    db.session.add(row)
    db.session.commit()
    flash_ok("Saved search.")
    return htmx_redirect(url_for("opportunities.home"))


@bp.post("/categories")
@requires_role("member")
def add_category():
    try:
        code = check_choice(form_str("code") or "", KINDS, "category")
        label = form_str("label", max_len=120) or KIND_LABELS[code]
        row = db.session.execute(Category.scoped().where(Category.code == code).limit(1)).scalar_one_or_none()
        if row is None:
            row = Category(workspace_id=current_workspace_id(), code=code, label=label, active=True)
            db.session.add(row)
        else:
            row.label = label
            row.active = True
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home"))
    db.session.commit()
    flash_ok("Saved category.")
    return htmx_redirect(url_for("opportunities.home"))


@bp.post("/weights")
@requires_role("member")
def save_weights():
    row = db.session.execute(ScoreWeight.scoped().limit(1)).scalar_one_or_none()
    if row is None:
        row = ScoreWeight(workspace_id=current_workspace_id(), **DEFAULT_WEIGHTS)
        db.session.add(row)
    try:
        for name in WEIGHT_FIELDS:
            raw = form_str(name)
            if raw is not None:
                setattr(row, name, raw)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home"))
    db.session.commit()
    flash_ok("Saved ranking weights.")
    return htmx_redirect(url_for("opportunities.home"))
