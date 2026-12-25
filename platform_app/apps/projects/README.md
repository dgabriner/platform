# Project Builder (`projects`)

Daily execution system: Today command center, projects, tasks, costs, notes, and reviewable
agent assignments. Workspace-scoped.

## What is here

| Piece | Where |
|---|---|
| Today | `/projects/` |
| Weekly review | `/projects/weekly` |
| Templates | `/projects/templates` |
| Project detail | `/projects/<id>?view=list\|kanban\|calendar\|milestones\|timeline` |
| Task edit | `/projects/tasks/<id>` |
| Inbox | `/projects/?focus=due_soon`, `overdue`, or `stale` |
| Quick add | `POST /projects/quick` |
| Tables | `pb_projects`, `pb_tasks`, `pb_goals`, `pb_milestones`, `pb_checklist_items`, `pb_task_deps`, `pb_cost_items`, `pb_notes`, `pb_assignments` |
| API | `/api/v1/projects`, `/api/v1/tasks`, plus generated CRUD for the new tables |
| Seed | `flask seed` still loads the original two fake projects. `make demo` also loads four example operating projects. |

## Hierarchy

Area (free text) -> Goal -> Program (`kind=program`) -> Project -> Milestone -> Task -> Subtask.

A task may depend on another task in the same project. Checklists, recurrence, assignee, and
`source_app` / `source_ref` live on the task.

## Costs

Cost rows are `planned`, `committed`, or `actual`. Planned rows are not payments. The project
page shows variance, remaining contingency, upcoming purchases, and estimated completion cost.

## Agent assignments

Assignments store a spec, inputs, allowed actions, acceptance, status, output, errors, retries,
and cost. Allowed actions cannot include spending, production changes, contacting third parties,
or other-workspace access. The app records review. It does not run agents.

## Cross-app tasks

Other apps must not import this package. A later core proposal interface is specified in
`docs/specs/projects-cross-app-tasks.md`. Tasks can already store `source_app` and `source_ref`.
