"""Acquisition workbench pages: fast add, desk, dossier facts, compare, underwriting,
saved searches, activity and a research summary. Listing URLs are stored, never fetched.
Nothing is emailed, texted or submitted as an offer.
"""
from datetime import timedelta
from urllib.parse import urlparse

from flask import redirect, render_template, request, url_for

from platform_app.apps.realestate.compare import MAX_COMPARE, comparison_table, parse_ids
from platform_app.apps.realestate.desk import (
    activities_for, desks_by_property, facts_for, get_desk, get_or_create_desk, scenarios_for, touch,
)
from platform_app.apps.realestate.dossier import FIELD_KEYS, dossier_for
from platform_app.apps.realestate.examples import load_workbench_examples
from platform_app.apps.realestate.models.activity import ACTIVITY_KINDS, Activity
from platform_app.apps.realestate.models.compare_set import CompareMember, CompareSet
from platform_app.apps.realestate.models.dossier_fact import DossierFact
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.models.saved_search import SavedSearch
from platform_app.apps.realestate.models.scenario import UnderwriteScenario
from platform_app.apps.realestate.pipeline import (
    DRIVE_METHODS, FACT_KINDS, FINANCING_KINDS, FINANCING_LABELS, status_label,
)
from platform_app.apps.realestate.underwrite import run_scenario, scenario_from_model
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db
from platform_app.core.ui import (
    bool_field, flash_error, flash_ok, form_str, htmx_redirect, optional_float, optional_int,
    parse_date, require_write,
)
from platform_app.core.utils import to_local, utcnow
from platform_app.core.workspaces import current_workspace_id


def _today():
    from flask import current_app
    tz = current_app.config.get("DISPLAY_TZ", "America/Los_Angeles")
    return to_local(utcnow(), tz).date()


def _safe_http_url(url: str | None) -> str | None:
    if not url:
        return None
    text = url.strip()
    if text.startswith(("https://", "http://")) and " " not in text and len(text) <= 1000:
        return text
    raise ValueError("listing URL must start with http:// or https://")


def _name_from_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc or "listing"
    path = (parsed.path or "").strip("/")
    label = f"Listing {host}" + (f" / {path}" if path else "")
    return label[:200]


def workbench_home_context(rows) -> dict:
    """Extra home-page data: pipeline counts, overdue follow-ups, saved searches."""
    from platform_app.apps.realestate.desk import overdue_follow_ups, upcoming_deadlines
    from platform_app.apps.realestate.pipeline import PIPELINE_STAGES, STATUS_LABELS
    ws = current_workspace_id()
    today = _today()
    desks = desks_by_property(ws)
    overdue = overdue_follow_ups(ws, today)
    deadlines = upcoming_deadlines(ws, today, today + timedelta(days=14))
    searches = db.session.execute(
        SavedSearch.scoped().order_by(SavedSearch.name, SavedSearch.id).limit(50)
    ).scalars().all()
    sets = db.session.execute(
        CompareSet.scoped().order_by(CompareSet.name, CompareSet.id).limit(50)
    ).scalars().all()
    favorites = {pid for pid, d in desks.items() if d.favorite}
    pipeline_counts = {s: sum(1 for p in rows if p.status == s) for s in PIPELINE_STAGES}
    # Legacy shortlist values stay countable on the workbench.
    for legacy in ("new", "watching"):
        pipeline_counts[legacy] = sum(1 for p in rows if p.status == legacy)
    return {
        "desks": desks,
        "overdue_follow_ups": overdue,
        "upcoming_deadlines": deadlines,
        "saved_searches": searches,
        "compare_sets": sets,
        "favorite_ids": favorites,
        "pipeline_counts": pipeline_counts,
        "pipeline_labels": STATUS_LABELS,
        "today": today,
    }


def register(bp):
    @bp.post("/fast")
    @requires_role("member")
    def fast_add():
        """Create a property from a listing URL and/or typed fields. The URL is never fetched."""
        try:
            listing_url = _safe_http_url(form_str("listing_url", max_len=1000))
            name = form_str("name")
            if not name and listing_url:
                name = _name_from_url(listing_url)
            if not name:
                raise ValueError("name or listing URL is required")
            status = form_str("status") or "discovered"
            from platform_app.apps.realestate.pipeline import STATUSES
            if status not in STATUSES:
                raise ValueError("invalid status")
            obj = Property(
                workspace_id=current_workspace_id(),
                name=name,
                status=status,
                listing_url=listing_url,
                address=form_str("address"),
                county=form_str("county"),
                state=form_str("state", max_len=40) or "CA",
                price=optional_float("price"),
                acreage=optional_float("acreage"),
                apn=form_str("apn", max_len=40),
                notes=form_str("notes", max_len=5000),
            )
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.home"))
        db.session.add(obj)
        db.session.commit()
        from platform_app.apps.realestate.changes import queue_change_alerts
        queue_change_alerts("page")
        flash_ok(f"Added {obj.name}.")
        return htmx_redirect(url_for("realestate.detail", item_id=obj.id))

    @bp.post("/examples")
    @requires_role("member")
    def load_examples():
        result = load_workbench_examples(current_workspace_id())
        from platform_app.apps.realestate.changes import queue_change_alerts
        queue_change_alerts("page")
        flash_ok(f"Workbench examples: {result['added']} added.")
        return htmx_redirect(url_for("realestate.home"))

    @bp.post("/<int:item_id>/desk")
    @requires_role("member")
    def save_desk(item_id):
        prop = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
        desk = get_or_create_desk(prop)
        try:
            desk.favorite = bool_field("favorite", default=False)
            desk.tags = form_str("tags", max_len=400)
            desk.contact_name = form_str("contact_name")
            desk.contact_phone = form_str("contact_phone", max_len=40)
            desk.contact_email = form_str("contact_email")
            desk.follow_up_on = parse_date("follow_up_on")
            method = form_str("drive_method")
            if method and method not in DRIVE_METHODS:
                raise ValueError("invalid drive method")
            desk.drive_method = method
            miles = optional_float("straight_line_miles")
            desk.straight_line_miles = miles
            touch(desk)
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash_error(str(exc))
            return redirect(url_for("realestate.detail", item_id=item_id))
        db.session.commit()
        flash_ok("Desk updated.")
        return htmx_redirect(url_for("realestate.detail", item_id=item_id))

    @bp.post("/<int:item_id>/facts")
    @requires_role("member")
    def save_fact(item_id):
        prop = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
        try:
            key = form_str("field_key", required=True)
            if key not in FIELD_KEYS:
                raise ValueError("unknown dossier field")
            kind = form_str("fact_kind") or "unknown"
            if kind not in FACT_KINDS:
                raise ValueError("invalid fact kind")
            value = form_str("value_text", max_len=500)
            source = form_str("source")
            as_of = parse_date("as_of")
            notes = form_str("notes", max_len=500)
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.detail", item_id=item_id))
        fact = db.session.execute(
            db.select(DossierFact).where(DossierFact.workspace_id == prop.workspace_id,
                                         DossierFact.property_id == prop.id,
                                         DossierFact.field_key == key)
        ).scalar_one_or_none()
        if fact is None:
            fact = DossierFact(workspace_id=prop.workspace_id, property_id=prop.id, field_key=key)
            db.session.add(fact)
        fact.value_text = value
        fact.fact_kind = kind if value else "unknown"
        fact.source = source
        fact.as_of = as_of
        fact.notes = notes
        touch(fact)
        db.session.commit()
        flash_ok(f"Saved {key.replace('_', ' ')}.")
        return htmx_redirect(url_for("realestate.detail", item_id=item_id) + "#dossier-intel")

    @bp.post("/<int:item_id>/activity")
    @requires_role("member")
    def add_activity(item_id):
        prop = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
        try:
            kind = form_str("kind") or "note"
            if kind not in ACTIVITY_KINDS:
                raise ValueError("invalid activity kind")
            body = form_str("body", required=True, max_len=500)
            due_on = parse_date("due_on")
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.detail", item_id=item_id))
        db.session.add(Activity(workspace_id=prop.workspace_id, property_id=prop.id,
                                kind=kind, body=body, due_on=due_on, done=False))
        db.session.commit()
        flash_ok("Activity recorded. Nothing was sent.")
        return htmx_redirect(url_for("realestate.detail", item_id=item_id))

    @bp.post("/searches")
    @requires_role("member")
    def save_search():
        try:
            name = form_str("name", required=True)
            query = form_str("query_string", max_len=500) or ""
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.home"))
        db.session.add(SavedSearch(workspace_id=current_workspace_id(), name=name, query_string=query))
        db.session.commit()
        flash_ok(f"Saved search {name}.")
        return htmx_redirect(url_for("realestate.home"))

    @bp.get("/compare")
    @requires_role("viewer")
    def compare():
        ids = parse_ids(request.args.getlist("ids") or request.args.getlist("id"))
        set_id = request.args.get("set", type=int)
        named = None
        if set_id is not None:
            named = CompareSet.get_scoped_or_404(set_id, f"Comparison set {set_id} not found")
            ids = [m.property_id for m in named.members][:MAX_COMPARE]
        props = []
        for pid in ids:
            props.append(Property.get_scoped_or_404(pid, f"Property {pid} not found"))
        desks = desks_by_property(current_workspace_id())
        table = comparison_table(props, desks)
        sets = db.session.execute(CompareSet.scoped().order_by(CompareSet.name).limit(50)).scalars().all()
        return render_template("realestate/compare.html", table=table, ids=ids, named=named,
                               compare_sets=sets, can_write=require_write(), max_compare=MAX_COMPARE)

    @bp.post("/compare-sets")
    @requires_role("member")
    def save_compare_set():
        try:
            name = form_str("name", required=True)
            ids = parse_ids(request.form.getlist("ids") or [request.form.get("ids") or ""])
            if len(ids) < 2:
                raise ValueError("pick at least two properties")
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.compare"))
        for pid in ids:
            Property.get_scoped_or_404(pid, f"Property {pid} not found")
        row = CompareSet(workspace_id=current_workspace_id(), name=name)
        db.session.add(row)
        db.session.flush()
        for i, pid in enumerate(ids):
            db.session.add(CompareMember(workspace_id=current_workspace_id(), set_id=row.id,
                                         property_id=pid, position=i))
        db.session.commit()
        flash_ok(f"Saved comparison {name}.")
        return htmx_redirect(url_for("realestate.compare", set=row.id))

    @bp.get("/underwrite")
    @requires_role("viewer")
    def underwrite_lab():
        prop_id = request.args.get("property_id", type=int)
        prop = None
        scenarios = []
        results = []
        paired = []
        if prop_id is not None:
            prop = Property.get_scoped_or_404(prop_id, f"Property {prop_id} not found")
            scenarios = scenarios_for(prop)
            results = [run_scenario(scenario_from_model(s), price=prop.price) for s in scenarios]
        paired = list(zip(scenarios, results))
        preview = None
        if request.args.get("preview") == "1" and prop is not None:
            preview = run_scenario({"financing_kind": request.args.get("financing_kind") or "conventional",
                                    "purchase_price": prop.price}, price=prop.price)
        return render_template("realestate/underwrite.html", prop=prop, scenarios=scenarios,
                               results=results, paired=paired, preview=preview, can_write=require_write(),
                               financing_kinds=FINANCING_KINDS, financing_labels=FINANCING_LABELS)

    @bp.post("/<int:item_id>/scenarios")
    @requires_role("member")
    def save_scenario(item_id):
        prop = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
        try:
            kind = form_str("financing_kind") or "conventional"
            if kind not in FINANCING_KINDS:
                raise ValueError("invalid financing kind")
            name = form_str("name") or FINANCING_LABELS[kind]
            row = UnderwriteScenario(
                workspace_id=prop.workspace_id, property_id=prop.id, name=name, financing_kind=kind,
                purchase_price=optional_float("purchase_price") or prop.price,
                down_payment_pct=optional_float("down_payment_pct"),
                loan_rate_pct=optional_float("loan_rate_pct"),
                loan_term_years=optional_int("loan_term_years"),
                closing_cost=optional_float("closing_cost"),
                rehab_cost=optional_float("rehab_cost"),
                tax_annual=optional_float("tax_annual"),
                insurance_annual=optional_float("insurance_annual"),
                utilities_monthly=optional_float("utilities_monthly"),
                opex_monthly=optional_float("opex_monthly"),
                rent_monthly=optional_float("rent_monthly"),
                vacancy_pct=optional_float("vacancy_pct"),
                capex_annual=optional_float("capex_annual"),
                hold_years=optional_int("hold_years"),
                resale_price=optional_float("resale_price"),
                selling_cost_pct=optional_float("selling_cost_pct"),
                target_coc_pct=optional_float("target_coc_pct"),
                target_dscr=optional_float("target_dscr"),
                notes=form_str("notes", max_len=5000),
            )
        except (ValueError, TypeError) as exc:
            flash_error(str(exc))
            return redirect(url_for("realestate.underwrite_lab", property_id=item_id))
        db.session.add(row)
        db.session.commit()
        flash_ok(f"Saved scenario {row.name}.")
        return htmx_redirect(url_for("realestate.underwrite_lab", property_id=item_id))

    @bp.get("/<int:item_id>/summary")
    @requires_role("viewer")
    def research_summary(item_id):
        prop = Property.get_scoped_or_404(item_id, f"Property {item_id} not found")
        dossier = dossier_for(prop, facts_for(prop))
        desk = get_desk(prop)
        scenarios = [run_scenario(scenario_from_model(s), price=prop.price) for s in scenarios_for(prop)]
        return render_template("realestate/summary.html", prop=prop, dossier=dossier, desk=desk,
                               scenarios=scenarios, activities=activities_for(prop),
                               status_label=status_label(prop.status))

    return bp
