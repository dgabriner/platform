"""Opportunities pages. Every page reads and writes only the current workspace's rows."""
from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.opportunities.import_csv import (
    MAX_IMPORT_ROWS,
    MAX_UPLOAD_BYTES,
    ImportLimitError,
    decode_upload,
    import_opportunities_csv,
)
from platform_app.apps.opportunities.models.opportunity import Opportunity
from platform_app.apps.opportunities.models.followup import FollowUp
from platform_app.apps.opportunities.models.material import Material
from platform_app.apps.opportunities.models.saved_search import SavedSearch
from platform_app.apps.opportunities.models.work_item import WorkItem
from platform_app.apps.opportunities.models.category import Category
from platform_app.apps.opportunities.models.score_weight import WEIGHT_FIELDS
from platform_app.apps.opportunities.qualify import DEFAULT_WEIGHTS, load_weights, score_opportunity
from platform_app.apps.opportunities.rules import (
    ELIGIBILITY,
    ELIGIBILITY_LABELS,
    KIND_LABELS,
    KINDS,
    LIFECYCLE,
    OWNER_AREA_LABELS,
    OWNER_AREAS,
    SAVED_VIEWS,
    STATUS_LABELS,
    STATUSES,
    WORK_KINDS,
    check_amounts,
    check_choice,
    check_days,
    check_score,
    check_source_url,
    join_categories,
    safe_http_url,
    split_categories,
)
from platform_app.apps.opportunities.summary import home_summary
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error,
    flash_ok,
    form_str,
    htmx_redirect,
    parse_date,
    require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("opportunities", __name__, url_prefix="/opportunities")


@bp.app_template_filter("safe_http_url")
def _safe_http_url(url):
    return safe_http_url(url)


def _choices(codes, labels):
    return [(code, labels[code]) for code in codes]


def workspace_kind_labels():
    """Catalog labels, with any workspace category label applied on top."""
    labels = dict(KIND_LABELS)
    rows = db.session.execute(Category.scoped().limit(50)).scalars().all()
    for row in rows:
        if row.active and row.code in labels and row.label:
            labels[row.code] = row.label
    return labels


def _parse():
    name = form_str("name", required=True)
    kind = check_choice(form_str("kind") or "grant", KINDS, "type")
    status = check_choice(form_str("status") or "new", STATUSES, "status")
    owner_area = check_choice(form_str("owner_area") or "sf_lv", OWNER_AREAS, "owner area")
    source_url = check_source_url(form_str("source_url", max_len=1000))
    notes = form_str("notes", max_len=5000)
    deadline = parse_date("deadline")
    amount_min, amount_max = check_amounts(form_str("amount_min"), form_str("amount_max"))
    data = dict(
        name=name, kind=kind, status=status, owner_area=owner_area, source_url=source_url,
        notes=notes, deadline=deadline, amount_min=amount_min, amount_max=amount_max,
    )
    if "eligibility" in request.form:
        data["eligibility"] = check_choice(form_str("eligibility") or "unknown", ELIGIBILITY, "eligibility")
    if "organization" in request.form:
        data["organization"] = form_str("organization", max_len=200)
    if "categories" in request.form:
        data["categories"] = join_categories(split_categories(form_str("categories", max_len=400)))
    if "geography" in request.form:
        data["geography"] = form_str("geography", max_len=200)
    if "business_areas" in request.form:
        data["business_areas"] = form_str("business_areas", max_len=200)
    if "cycle" in request.form:
        data["cycle"] = form_str("cycle", max_len=80)
    if "matching_funds" in request.form:
        raw = form_str("matching_funds")
        data["matching_funds"] = None if raw is None else check_amounts(raw, None)[0]
    if "probability" in request.form:
        data["probability"] = check_score(form_str("probability"), "probability")
    if "strategic_relevance" in request.form:
        data["strategic_relevance"] = check_score(form_str("strategic_relevance"), "strategic_relevance")
    if "complexity" in request.form:
        data["complexity"] = check_score(form_str("complexity"), "complexity")
    if "economic_benefit" in request.form:
        raw = form_str("economic_benefit")
        data["economic_benefit"] = None if raw is None else check_amounts(raw, None)[0]
    if "time_to_benefit_days" in request.form:
        data["time_to_benefit_days"] = check_days(form_str("time_to_benefit_days"))
    if "ongoing_obligations" in request.form:
        data["ongoing_obligations"] = form_str("ongoing_obligations", max_len=5000)
    if "capacity_required" in request.form:
        data["capacity_required"] = form_str("capacity_required", max_len=5000)
    if "follow_up_on" in request.form:
        data["follow_up_on"] = parse_date("follow_up_on")
    if "repayable" in request.form:
        data["repayable"] = request.form.get("repayable") in {"1", "true", "on", "yes"}
    return data


def _page_context():
    view = (request.args.get("view") or "").strip() or None
    saved = None
    saved_id = request.args.get("saved")
    if saved_id:
        saved = SavedSearch.get_scoped_or_404(int(saved_id), "Saved search not found")
    workspace_id = current_workspace_id()
    summary = home_summary(workspace_id, view=view, saved=saved)
    groups = {kind: [row for row in summary["rows"] if row.kind == kind] for kind in KINDS}
    saved_weights = load_weights(workspace_id) or dict(DEFAULT_WEIGHTS)
    categories = db.session.execute(
        Category.scoped().order_by(Category.code).limit(50)
    ).scalars().all()
    kind_labels = workspace_kind_labels()
    return dict(
        summary=summary, groups=groups, kinds=KINDS, kind_labels=kind_labels,
        status_labels=STATUS_LABELS, owner_labels=OWNER_AREA_LABELS,
        eligibility_labels=ELIGIBILITY_LABELS, saved_views=SAVED_VIEWS,
        kind_choices=_choices(KINDS, kind_labels),
        status_choices=_choices(STATUSES, STATUS_LABELS),
        owner_choices=_choices(OWNER_AREAS, OWNER_AREA_LABELS),
        eligibility_choices=_choices(ELIGIBILITY, ELIGIBILITY_LABELS),
        can_write=require_write(),
        import_max_kib=MAX_UPLOAD_BYTES // 1024,
        import_max_rows=MAX_IMPORT_ROWS,
        view=view,
        weight_fields=WEIGHT_FIELDS,
        saved_weights=saved_weights,
        categories=categories,
    )


@bp.get("/")
@requires_role("viewer")
def home():
    return render_template("opportunities/home.html", **_page_context())


@bp.post("/")
@requires_role("member")
def create():
    try:
        data = _parse()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home"))
    obj = Opportunity(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added {obj.name}.")
    return htmx_redirect(url_for("opportunities.home"))


@bp.post("/import")
@requires_role("member")
def import_csv():
    """Upload a UTF-8 CSV. Caps: 256 KiB and 500 rows. Per-line errors do not roll back good rows."""
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        flash_error("Choose a CSV file to import")
        return redirect(url_for("opportunities.home"))
    try:
        text = decode_upload(upload.read())
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home")), 400
    except UnicodeDecodeError:
        flash_error("CSV must be UTF-8")
        return redirect(url_for("opportunities.home"))
    try:
        result = import_opportunities_csv(text, commit=True)
    except ImportLimitError as exc:
        flash_error(str(exc))
        return redirect(url_for("opportunities.home")), 400
    parts = []
    if result["added"]:
        parts.append(f"{result['added']} added")
    if result["updated"]:
        parts.append(f"{result['updated']} updated")
    if parts:
        flash_ok(f"Import complete: {', '.join(parts)}.")
    if result["errors"]:
        flash_error("; ".join(result["errors"][:8]))
    if not parts and not result["errors"]:
        flash_error("No opportunities imported")
    return htmx_redirect(url_for("opportunities.home"))


@bp.get("/<int:item_id>")
@requires_role("viewer")
def detail(item_id):
    obj = Opportunity.get_scoped_or_404(item_id, f"Opportunity {item_id} not found")
    scored = score_opportunity(obj, weights=load_weights(obj.workspace_id))
    work_items = db.session.execute(
        WorkItem.scoped().where(WorkItem.opportunity_id == obj.id).order_by(WorkItem.id)
    ).scalars().all()
    followups = db.session.execute(
        FollowUp.scoped().where(FollowUp.opportunity_id == obj.id).order_by(FollowUp.due_on)
    ).scalars().all()
    materials = db.session.execute(
        Material.scoped().where(Material.approved.is_(True)).order_by(Material.title).limit(50)
    ).scalars().all()
    return render_template(
        "opportunities/detail.html", item=obj, kind_labels=workspace_kind_labels(),
        status_labels=STATUS_LABELS, owner_labels=OWNER_AREA_LABELS,
        eligibility_labels=ELIGIBILITY_LABELS, scored=scored, work_items=work_items,
        followups=followups, materials=materials, can_write=require_write(),
        status_choices=_choices(STATUSES, STATUS_LABELS),
        lifecycle=LIFECYCLE, work_kinds=WORK_KINDS,
        eligibility_choices=_choices(ELIGIBILITY, ELIGIBILITY_LABELS),
        communications=obj.communications, findings=obj.findings,
    )
