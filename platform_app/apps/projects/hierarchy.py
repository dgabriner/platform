"""Subtasks, dependencies, and blocked-task helpers."""
from platform_app.apps.projects.models.task import Task
from platform_app.apps.projects.models.task_dep import TaskDep
from platform_app.core.extensions import db


OPEN = ("todo", "doing", "blocked")


def deps_for(workspace_id: int) -> list[TaskDep]:
    return db.session.execute(
        db.select(TaskDep).where(TaskDep.workspace_id == workspace_id)
    ).scalars().all()


def unfinished_blockers(task, tasks_by_id, deps) -> list:
    blockers = []
    for dep in deps:
        if dep.task_id != task.id:
            continue
        other = tasks_by_id.get(dep.depends_on_id)
        if other is not None and other.status != "done":
            blockers.append(other)
    return blockers


def is_blocked(task, tasks_by_id, deps) -> bool:
    if task.status == "done":
        return False
    if task.status == "blocked":
        return True
    return bool(unfinished_blockers(task, tasks_by_id, deps))


def would_cycle(task_id: int, depends_on_id: int, deps) -> bool:
    """True if adding task_id depends on depends_on_id would cycle."""
    if task_id == depends_on_id:
        return True
    graph = {}
    for dep in deps:
        graph.setdefault(dep.task_id, []).append(dep.depends_on_id)
    graph.setdefault(task_id, []).append(depends_on_id)
    seen = set()
    stack = [depends_on_id]
    while stack:
        node = stack.pop()
        if node == task_id:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return False


def add_dependency(task: Task, depends_on: Task) -> TaskDep:
    if task.workspace_id != depends_on.workspace_id:
        raise ValueError("dependency must stay in this workspace")
    if task.project_id != depends_on.project_id:
        raise ValueError("dependency must stay in the same project")
    existing = deps_for(task.workspace_id)
    if would_cycle(task.id, depends_on.id, existing):
        raise ValueError("that dependency would cycle")
    row = TaskDep(workspace_id=task.workspace_id, task_id=task.id, depends_on_id=depends_on.id)
    db.session.add(row)
    return row
