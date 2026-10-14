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
from platform_app.apps.opportunities.rules import (
    KIND_LABELS,
    KINDS,
    OWNER_AREA_LABELS,
    OWNER_AREAS,
    STATUS_LABELS,
    STATUSES,
    check_amounts,
    check_choice,
    check_source_url,
    safe_http_url,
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


def _parse():
    name = form_str("name", required=True)
    kind = check_choice(form_str("kind") or "grant", KINDS, "type")
    status = check_choice(form_str("status") or "new", STATUSES, "status")
    owner_area = check_choice(form_str("owner_area") or "sf_lv", OWNER_AREAS, "owner area")
    source_url = check_source_url(form_str("source_url", max_len=1000))
    notes = form_str("notes", max_len=5000)
    deadline = parse_date("deadline")
    amount_min, amount_max = check_amounts(form_str("amount_min"), form_str("amount_max"))
    return dict(
        name=name, kind=kind, status=status, owner_area=owner_area, source_url=source_url,
        notes=notes, deadline=deadline, amount_min=amount_min, amount_max=amount_max,
    )


def _page_context():
    summary = home_summary(current_workspace_id())
    groups = {kind: [row for row in summary["rows"] if row.kind == kind] for kind in KINDS}
    return dict(
        summary=summary, groups=groups, kinds=KINDS, kind_labels=KIND_LABELS,
        status_labels=STATUS_LABELS, owner_labels=OWNER_AREA_LABELS,
        kind_choices=_choices(KINDS, KIND_LABELS),
        status_choices=_choices(STATUSES, STATUS_LABELS),
        owner_choices=_choices(OWNER_AREAS, OWNER_AREA_LABELS),
        can_write=require_write(),
        import_max_kib=MAX_UPLOAD_BYTES // 1024,
        import_max_rows=MAX_IMPORT_ROWS,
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
    return render_template(
        "opportunities/detail.html", item=obj, kind_labels=KIND_LABELS,
        status_labels=STATUS_LABELS, owner_labels=OWNER_AREA_LABELS,
    )
