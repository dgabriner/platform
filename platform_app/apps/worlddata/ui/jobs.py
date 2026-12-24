"""Research jobs: deterministic manifests, human approval, no provider calls."""
from flask import Blueprint, redirect, render_template, url_for

from platform_app.apps.worlddata.models.research_job import JOB_STATUSES, ResearchJob
from platform_app.apps.worlddata.models.research_question import (
    QUESTION_KINDS, QUESTION_STATUSES, ResearchQuestion,
)
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.research_jobs import (
    build_manifest, dumps_manifest, refuse_provider_run, wrap_untrusted,
)
from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_int
from platform_app.core.ui import flash_error, flash_ok, form_str, htmx_redirect, optional_int, require_write
from platform_app.core.utils import utcnow
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("worlddata_jobs", __name__, url_prefix="/worlddata/research")


def _thesis_choices():
    rows = db.session.execute(Thesis.scoped().order_by(Thesis.title).limit(200)).scalars().all()
    return [("", "no thesis")] + [(str(t.id), t.title[:80]) for t in rows]


@bp.get("/")
@requires_role("viewer")
def research_home():
    jobs = db.session.execute(
        ResearchJob.scoped().order_by(ResearchJob.id.desc()).limit(100)
    ).scalars().all()
    questions = db.session.execute(
        ResearchQuestion.scoped().order_by(ResearchQuestion.id.desc()).limit(100)
    ).scalars().all()
    return render_template(
        "worlddata/research.html", jobs=jobs, questions=questions,
        can_write=require_write(), thesis_choices=_thesis_choices(),
        kind_choices=[(k, k) for k in QUESTION_KINDS],
        status_choices=[(s, s) for s in QUESTION_STATUSES],
        job_statuses=JOB_STATUSES)


@bp.post("/questions")
@requires_role("member")
def create_question():
    try:
        text = form_str("text", required=True, max_len=4000)
        kind = form_str("kind") or "question"
        if kind not in QUESTION_KINDS:
            raise ValueError("invalid kind")
        thesis_id = optional_int("thesis_id")
        if thesis_id is not None:
            Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
        competing = optional_int("competing_with_id")
        if competing is not None:
            ResearchQuestion.get_scoped_or_404(competing, "Competing question not found")
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata_jobs.research_home"))
    obj = ResearchQuestion(
        workspace_id=current_workspace_id(), thesis_id=thesis_id, text=text,
        kind=kind, competing_with_id=competing)
    db.session.add(obj)
    db.session.commit()
    flash_ok("Added research question.")
    return htmx_redirect(url_for("worlddata_jobs.research_home"))


@bp.post("/jobs")
@requires_role("member")
def create_job():
    try:
        question = form_str("question", required=True, max_len=4000)
        thesis_id = optional_int("thesis_id")
        if thesis_id is not None:
            Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
        token_raw = form_str("token_budget") or "0"
        cost_raw = form_str("cost_budget_cents") or "0"
        token_budget = parse_int(token_raw, field="token_budget", min=0, max=1_000_000)
        cost_budget = parse_int(cost_raw, field="cost_budget_cents", min=0, max=1_000_000)
        sources_raw = form_str("sources", max_len=4000) or ""
        sources = [line.strip() for line in sources_raw.splitlines() if line.strip()]
        refuse_provider_run("none")
        manifest = build_manifest(
            question=question, thesis_id=thesis_id, sources=sources,
            token_budget=token_budget, cost_budget_cents=cost_budget)
        wrapped = wrap_untrusted(sources_raw) if sources_raw else ""
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata_jobs.research_home"))
    obj = ResearchJob(
        workspace_id=current_workspace_id(), thesis_id=thesis_id, question=question,
        status="planned", provider="none", token_budget=token_budget,
        cost_budget_cents=cost_budget, approval_required=True,
        manifest_json=dumps_manifest(manifest),
        artifact_note=wrapped or None, created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Created research job. Provider remains none until a later approved slice.")
    return htmx_redirect(url_for("worlddata_jobs.research_home"))


@bp.post("/jobs/<int:item_id>/approve")
@requires_role("member")
def approve_job(item_id):
    obj = ResearchJob.get_scoped_or_404(item_id, f"Research job {item_id} not found")
    obj.approved_at = utcnow()
    obj.status = "collecting"
    db.session.commit()
    flash_ok("Approved research job for manual collection.")
    return htmx_redirect(url_for("worlddata_jobs.research_home"))
