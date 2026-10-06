# Project Builder (`projects`)

Plan things to build: home and land projects (a fence, a well, a barn), maker builds, or software.
The research brief leaves the scope open, so this shell assumes a general project planner. It is
the Phase 2 starter shell: workspace-scoped projects and tasks with a page, an API, admin views,
seed rows and tests.

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/projects/` (projects with task progress, task board), nav entry "Projects" |
| Tables | `pb_projects` (name, status, description, target_date, budget), `pb_tasks` (project_id, title, status, due_date, estimate_hours, notes) |
| API | `/api/v1/projects` (scopes `projects:read`, `projects:write`), `/api/v1/tasks` (scopes `tasks:read`, `tasks:write`, filter `?project_id=`) |
| Admin | `/admin/admin_projects/`, `/admin/admin_tasks/` (menu "Project Builder") |
| Seed | two `Example ... (fake)` projects with four tasks |
| Migrations | `0016_pb_projects`, `0017_pb_tasks` |

Project `status` is `idea` (default), `active`, `paused` or `done`; task `status` is `todo`
(default), `doing` or `done`. A task's project must belong to the same workspace (422 otherwise)
and deleting a project deletes its tasks.

## Next steps

1. Milestones and task dependencies, then a timeline (Gantt-style) with critical path.
2. Materials (bill of materials with unit cost) and budget lines with budget vs actual and
   overrun alerts.
3. Phase 2 data connectors: optional GitHub issues for software projects; material cost
   estimates (lumber, steel) from shared price series. Keep this app independent of the others:
   share data through core tables or the API, never by importing another app.
4. An AI helper that breaks a goal into tasks.
