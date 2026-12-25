# Spec: Cross-app task proposals (future interface)

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** projects (interface only)
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

Other Platform apps can later propose a projects task with a stable source reference, without importing the projects package.

## Why now

A property closing deadline, a grant requirement, or a procurement decision should be able to become a task. The shared event or reference system must be specified and reviewed on its own.

## Scope
- In: store `source_app` and `source_ref` on `pb_tasks`; document the proposal payload.
- Out (non-goals): implementing a core event bus, importing one app from another, auto-creating tasks from other apps in this change.

## Allowed paths
- `platform_app/apps/projects/models/task.py`
- `docs/specs/projects-cross-app-tasks.md`

## Forbidden
- `platform_app/apps/X` importing `platform_app/apps/Y`
- A core bus landing in the same change as this note

## Proposed payload (not implemented here)

A later core module, reviewed separately, would accept:

| Field | Meaning |
|---|---|
| workspace_id | Current workspace only |
| source_app | App name, for example `realestate` |
| source_ref | Stable id in that app, for example `closing:184` |
| title | Task title |
| due_date | Optional date |
| project_hint | Optional project name |

Projects would upsert on `(workspace_id, source_app, source_ref)`. Other apps would call the core module. They would not import `platform_app.apps.projects`.

## Acceptance criteria (testable)
1. Given a task with `source_app` and `source_ref`, when it is saved, then both values round-trip in the current workspace.
2. This change does not add a cross-app import or a core proposal endpoint.

## Test plan
- Covered by projects OS model tests for source fields
- Review checks that no app imports another app

## Rollout
- Feature flag: none
- Migration plan: nullable columns on `pb_tasks`

## Open questions
None. The bus itself stays a separate spec and review.
