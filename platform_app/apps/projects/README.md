# Project Builder (`projects`)

Plan things to build: home and land projects, maker builds, software. Workspace-scoped
projects and tasks.

## What is here

| Piece | Where |
|---|---|
| Home page | `/projects/` |
| Detail page (P4.6) | `/projects/<id>` and `/api/v1/projects/<id>/detail`: fields, progress/budget, kanban tasks |
| Tables | `pb_projects` (`area`, `budget_spent`), `pb_tasks` (`priority`, `due_date`, `hours_spent`) |
| Inbox | `/projects/?focus=due_soon`, `overdue`, or `stale` |
| Quick add | `POST /projects/quick` (title, area, project, due date, priority, status) |
| Task CSV | `POST /projects/tasks/import`. Columns: title, area, project, due_date, priority, status |
| Progress | Percent done, hours used vs planned, budget spent vs planned, overdue tasks, sorted by urgency |
| API | `/api/v1/projects`, `/api/v1/tasks` |
| Seed | two fake projects with due dates, hours spent and budget spent |
| Migration | `0016`/`0017`, `0020_p25_first_feat` |

## First feature (P2.5)

Progress and budget tracking on the home page: percent of tasks done, hours spent vs estimate,
budget spent vs planned, overdue tasks (due date before today and not done), sorted so the
most urgent projects come first.

## Project detail (P4.6)

Each project name on the home page links to `/projects/<id>`. The page and
`GET /api/v1/projects/<id>/detail` (viewer, token scope `projects:read`) show:

- project fields (status, description, target date, budget and budget spent);
- progress metrics from `project_progress` (percent done, hours used vs planned, overdue count);
- tasks for this project grouped into kanban columns (`todo`, `doing`, `done`).

Another workspace's project is 404; its tasks stay hidden. With the app switched off both
routes are 404. No migration and no change under `platform_app/core/`.

## Daily task list

Projects group by area (free text; suggested labels are SF/LV, SF State, Farm Land & Real Estate,
Personal, Technology). Tasks have a priority of low, normal, or high. Due soon is an open task
due today through the next 7 days. Overdue is an open task with a past due date. Stale is an
open task that is not in those two lists and has not been touched for 14 days. Quick add creates
the project when the name is new. A blank project name becomes Inbox. The CSV import upserts on
project name plus title in the current workspace.

## Next steps

Milestones, dependencies, materials lists.
