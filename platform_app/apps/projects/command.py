"""Today command center: a short Do next list plus the groups that need a decision."""
from datetime import date, timedelta

from platform_app.apps.projects import STALE_DAYS
from platform_app.apps.projects.costs import budget_snapshot
from platform_app.apps.projects.hierarchy import is_blocked, unfinished_blockers
from platform_app.apps.projects.inbox import buckets
from platform_app.apps.projects.models.assignment import Assignment
from platform_app.apps.projects.models.cost_item import CostItem
from platform_app.apps.projects.models.milestone import Milestone
from platform_app.apps.projects.models.note import Note
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.models.task_dep import TaskDep
from platform_app.core.extensions import db

DO_NEXT_LIMIT = 7
RECENT_DAYS = 7
MILESTONE_DAYS = 21


def _priority_score(task, today: date) -> tuple:
    overdue = 1 if task.due_date and task.due_date < today else 0
    due_today = 1 if task.due_date == today else 0
    doing = 1 if task.status == "doing" else 0
    high = 1 if task.priority == "high" else 0
    due_ord = task.due_date.toordinal() if task.due_date else 10**9
    return (-overdue, -due_today, -doing, -high, due_ord, task.id)


def _task_card(task, *, reason: str, blockers=None) -> dict:
    return {
        "task": task,
        "reason": reason,
        "blockers": blockers or [],
        "project": task.project,
    }


def build_today(*, today: date | None = None) -> dict:
    today = today or date.today()
    projects = db.session.execute(Project.scoped().order_by(Project.id).limit(200)).scalars().all()
    tasks = db.session.execute(
        Task.scoped().order_by(Task.due_date.is_(None), Task.due_date, Task.id).limit(500)
    ).scalars().all()
    deps = db.session.execute(TaskDep.scoped()).scalars().all()
    notes = db.session.execute(Note.scoped().order_by(Note.id.desc()).limit(200)).scalars().all()
    milestones = db.session.execute(
        Milestone.scoped().order_by(Milestone.due_date.is_(None), Milestone.due_date, Milestone.id).limit(200)
    ).scalars().all()
    costs = db.session.execute(CostItem.scoped().limit(500)).scalars().all()
    assignments = db.session.execute(
        Assignment.scoped().order_by(Assignment.id.desc()).limit(100)
    ).scalars().all()

    tasks_by_id = {t.id: t for t in tasks}
    by_project = {}
    for task in tasks:
        by_project.setdefault(task.project_id, []).append(task)
    costs_by_project = {}
    for item in costs:
        costs_by_project.setdefault(item.project_id, []).append(item)

    inbox = buckets(tasks, today=today)
    blocked = []
    actionable = []
    for task in tasks:
        if task.status == "done":
            continue
        blockers = unfinished_blockers(task, tasks_by_id, deps)
        if is_blocked(task, tasks_by_id, deps):
            blocked.append(_task_card(task, reason="blocked", blockers=blockers))
            continue
        actionable.append(task)

    open_tasks = [t for t in tasks if t.status != "done"]
    due_today = [t for t in open_tasks if t.due_date == today]
    overdue = [t for t in open_tasks if t.due_date and t.due_date < today]
    do_next = sorted(actionable, key=lambda t: _priority_score(t, today))[:DO_NEXT_LIMIT]
    do_next_cards = []
    for task in do_next:
        if task.due_date and task.due_date < today:
            reason = "overdue"
        elif task.due_date == today:
            reason = "due today"
        elif task.status == "doing":
            reason = "in progress"
        elif task.priority == "high":
            reason = "high priority"
        else:
            reason = "next open work"
        do_next_cards.append(_task_card(task, reason=reason))

    decisions = [n for n in notes if n.kind == "decision" and n.status == "pending"]
    reviews = [a for a in assignments if a.status in ("review", "failed")]
    recent_cut = today - timedelta(days=RECENT_DAYS)
    recently_done = [
        t for t in tasks
        if t.status == "done" and (t.updated_at or t.created_at)
        and (t.updated_at or t.created_at).date() >= recent_cut
    ]
    upcoming_milestones = [
        m for m in milestones
        if m.status != "done" and m.due_date and today <= m.due_date <= today + timedelta(days=MILESTONE_DAYS)
    ]
    upcoming_deadlines = [
        t for t in actionable
        if t.due_date and today <= t.due_date <= today + timedelta(days=7)
    ]
    active = [p for p in projects if p.status == "active"]
    budget_concerns = []
    for project in projects:
        snap = budget_snapshot(project, costs_by_project.get(project.id, []), today=today)
        if snap["concern"] or (
            project.budget is not None and (project.budget_spent or 0) > project.budget
        ):
            budget_concerns.append({"project": project, "budget": snap})

    stale_projects = []
    stale_before = today - timedelta(days=STALE_DAYS)
    for project in active:
        rows = by_project.get(project.id, [])
        stamps = [(t.updated_at or t.created_at) for t in rows if (t.updated_at or t.created_at)]
        last = max(stamps).date() if stamps else (project.updated_at or project.created_at)
        last_date = last.date() if hasattr(last, "date") else last
        if last_date is None or last_date <= stale_before:
            stale_projects.append(project)

    attention_count = len(overdue) + len(due_today) + len(blocked) + len(decisions) + len(reviews)
    return {
        "today": today,
        "do_next": do_next_cards,
        "attention_count": attention_count,
        "due_today": due_today,
        "overdue": overdue,
        "blocked": blocked,
        "decisions": decisions,
        "reviews": reviews,
        "upcoming_deadlines": upcoming_deadlines,
        "active_projects": active,
        "recently_done": recently_done,
        "upcoming_milestones": upcoming_milestones,
        "budget_concerns": budget_concerns,
        "stale_projects": stale_projects,
        "inbox": inbox,
        "projects": projects,
        "tasks": tasks,
    }
