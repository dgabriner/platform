# Spec: Projects operating system

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** projects
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

Danny can open Projects, see a Today command center that names the next work, and run projects with milestones, subtasks, dependencies, costs, notes, templates, and reviewable agent assignments.

## Why now

The projects app already tracks tasks, due dates, hours, and budget. It does not yet help decide what to do today, or hold the rest of real project work.

## Hierarchy (simplest coherent)

Area (existing free text on a project) -> Goal (optional) -> Program (a project with kind `program`) -> Project -> Milestone -> Task -> Subtask (`parent_id`).

Also on a task: checklist items, finish-to-start dependencies, recurrence, assignee, source reference.

No separate Area or Program tables.

## Scope
- In: Today command center; goals, programs, milestones, subtasks, dependencies, checklists, recurrence; list, kanban, calendar, milestone, and timeline views; project templates; cost items with planned vs committed vs actual; notes and decisions; weekly review; internal agent assignment and review; four example demonstration projects loaded by `make demo`; source_app and source_ref on tasks.
- Out (non-goals): autonomous agent execution, live LLM calls, spending money, production changes, outbound contact, a shared cross-app event bus, dropping or renaming existing columns, changing existing test expected values.

## Allowed paths
- `platform_app/apps/projects/`
- `migrations/versions/0039_pb_os.py` and later generated project-app revisions that this change lands
- `docs/specs/projects-os.md`, `docs/specs/projects-cross-app-tasks.md`, `platform_app/apps/projects/README.md`
- `scripts/demo.sh` (load the four demonstration projects)
- `docs/migrations-reserved.md` (record 0039)
- `platform_app/core/static/css/app.css` (command-center layout only)

## Forbidden
- Cross-app imports, live API calls in tests, unrestricted agent authority, a second review pipeline, changing existing test assertions.

## Acceptance criteria (testable)
1. Given overdue, due-today, blocked, and pending-decision rows, when a viewer opens `/projects/`, then Today shows those groups and a short Do next list, and the existing inbox, progress, quick add, and kanban markers still render.
2. Given a parent task, when a member adds a subtask, then the subtask stores `parent_id` and appears on the project page.
3. Given task B depends on unfinished task A, when Today or the project page loads, then B is blocked.
4. Given a milestone with a due date, when the project page opens in milestone or calendar view, then that milestone is listed.
5. Given a member applies the farm irrigation template, then a project with milestones and tasks is created in the current workspace.
6. Given planned, committed, and actual cost items, when the project page loads, then variance, remaining contingency, upcoming purchases, and estimated completion cost are shown, and planned rows are not counted as payments.
7. Given a research note, when a member converts it to a task, then a task exists with the note title.
8. Given a pending decision, when Today loads, then it appears under decisions awaiting approval.
9. Given an agent assignment, when a member creates it, then allowed actions cannot include spend, production, third-party contact, or other-workspace access, and status starts as draft or assigned with no autonomous run.
10. Given `make demo` seed helpers, then farm irrigation, bakery equipment, property renovation, and software development example projects exist, and `flask seed` still creates only the original two fake projects.

## Test plan
- Unit: command center ranking, blocked-by-dependency, cost math, assignment action guard, weekly review summary
- Page: Today, project views, task edit, template apply, note-to-task, assignment create/review
- `make check` on the branch

## Rollout
- Feature flag: none (the pages are the app)
- Migration plan: additive tables and nullable columns only. Existing `pb_projects` and `pb_tasks` rows keep working with defaults.

## Open questions
None. Area stays free text. A program is a project with `kind=program`. Agent work is assignment and review only.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [ ] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)
