"""Weekly review: completed work, remaining commitments, risks, suggested priorities."""
from datetime import date, timedelta

from platform_app.apps.projects.command import build_today


def weekly_review(*, today: date | None = None) -> dict:
    today = today or date.today()
    start = today - timedelta(days=today.weekday())
    snap = build_today(today=today)
    completed = [
        t for t in snap["tasks"]
        if t.status == "done" and (t.updated_at or t.created_at)
        and start <= (t.updated_at or t.created_at).date() <= today
    ]
    remaining = [t for t in snap["tasks"] if t.status != "done"]
    risks = []
    if snap["overdue"]:
        risks.append(f"{len(snap['overdue'])} overdue commitments")
    if snap["blocked"]:
        risks.append(f"{len(snap['blocked'])} blocked tasks")
    if snap["budget_concerns"]:
        risks.append(f"{len(snap['budget_concerns'])} budget or resource concerns")
    if snap["stale_projects"]:
        risks.append(f"{len(snap['stale_projects'])} active projects without recent progress")
    if snap["decisions"]:
        risks.append(f"{len(snap['decisions'])} decisions waiting")
    suggested = [card["task"] for card in snap["do_next"][:5]]
    return {
        "today": today,
        "week_start": start,
        "completed": completed,
        "remaining": remaining,
        "risks": risks,
        "suggested": suggested,
        "decisions": snap["decisions"],
        "blocked": snap["blocked"],
        "budget_concerns": snap["budget_concerns"],
        "stale_projects": snap["stale_projects"],
    }
