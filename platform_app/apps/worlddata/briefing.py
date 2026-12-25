"""Deterministic daily and weekly intelligence briefings from stored research rows."""
from datetime import date, timedelta

from platform_app.apps.worlddata.dashboard import build_dashboard
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.extensions import db


def build_briefing(*, period: str = "daily", today: date | None = None) -> dict:
    today = today or date.today()
    days = 1 if period == "daily" else 7
    since = today - timedelta(days=days)
    dash = build_dashboard(today=today)
    evidence = db.session.execute(
        Evidence.scoped().where(Evidence.review_status == "accepted")
        .order_by(Evidence.observed_at.is_(None), Evidence.observed_at.desc(), Evidence.id.desc())
        .limit(40)
    ).scalars().all()
    recent = []
    for row in evidence:
        stamp = row.observed_at.date() if row.observed_at else (row.created_at.date() if row.created_at else None)
        if stamp is None or stamp >= since:
            recent.append(row)
    support = [e for e in recent if e.stance == "support"]
    weaken = [e for e in recent if e.stance == "weaken"]
    theses = {t.id: t for t in db.session.execute(Thesis.scoped()).scalars()}
    return {
        "period": period if period in ("daily", "weekly") else "daily",
        "since": since,
        "today": today,
        "changed": recent[:12],
        "support": support[:8],
        "weaken": weaken[:8],
        "uncertain": dash["open_questions"][:8],
        "due_reviews": dash["due_reviews"],
        "pending_evidence": dash["pending_evidence"],
        "open_forecasts": dash["open_forecasts"],
        "recent_news": dash["recent_news"],
        "theses": theses,
        "coverage_gaps": [c for c in dash["coverage"] if c["count"] == 0],
    }


def briefing_markdown(brief: dict) -> str:
    lines = [
        f"# World Data {brief['period']} briefing",
        f"Window: {brief['since'].isoformat()} to {brief['today'].isoformat()}",
        "",
        "## What changed",
    ]
    if not brief["changed"]:
        lines.append("No accepted evidence in this window.")
    for row in brief["changed"]:
        thesis = brief["theses"].get(row.thesis_id)
        title = thesis.title if thesis else f"thesis {row.thesis_id}"
        lines.append(f"- [{row.stance}] {row.title} ({title}; {row.epistemic_kind}; {row.source_name or row.source_type})")
    lines += ["", "## Evidence supporting current beliefs"]
    for row in brief["support"]:
        lines.append(f"- {row.title}")
    if not brief["support"]:
        lines.append("- None in this window.")
    lines += ["", "## Evidence weakening current beliefs"]
    for row in brief["weaken"]:
        lines.append(f"- {row.title}")
    if not brief["weaken"]:
        lines.append("- None in this window.")
    lines += ["", "## What remains uncertain"]
    for q in brief["uncertain"]:
        lines.append(f"- {q.kind}: {q.text}")
    if not brief["uncertain"]:
        lines.append("- No open research questions.")
    lines += ["", "## Theses requiring review"]
    for thesis in brief["due_reviews"]:
        lines.append(f"- {thesis.title} (review {thesis.next_review_at})")
    if not brief["due_reviews"]:
        lines.append("- None due.")
    lines += ["", "## Coverage gaps"]
    for gap in brief["coverage_gaps"]:
        lines.append(f"- {gap['label']}")
    if not brief["coverage_gaps"]:
        lines.append("- Every overview domain has at least one thesis.")
    lines += ["", "Citations point at stored evidence titles and thesis names. News items remain untrusted until reviewed."]
    return "\n".join(lines) + "\n"
