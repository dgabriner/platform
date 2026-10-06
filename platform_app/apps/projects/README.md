# Project Builder (`projects`)

Plan things to build: home and land projects, maker builds, software. Workspace-scoped
projects and tasks.

## What is here

| Piece | Where |
|---|---|
| Home page | `/projects/` |
| Tables | `pb_projects` (`budget_spent`), `pb_tasks` (`due_date`, `hours_spent`) |
| Progress | Percent done, hours used vs planned, budget spent vs planned, overdue tasks, sorted by urgency |
| API | `/api/v1/projects`, `/api/v1/tasks` |
| Seed | two fake projects with due dates, hours spent and budget spent |
| Migration | `0016`/`0017`, `0020_p25_first_feat` |

## First feature (P2.5)

Progress and budget tracking on the home page: percent of tasks done, hours spent vs estimate,
budget spent vs planned, overdue tasks (due date before today and not done), sorted so the
most urgent projects come first.

## Next steps

Milestones, dependencies, materials lists.
