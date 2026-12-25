# Spec: Record Alembic head 0046 on the migration registry

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** core
- **Risk tier:** T0   **Date:** 2026-12-24

## Outcome (one sentence, observable)

`docs/migrations-reserved.md` and `docs/agents/status.md` name `0046_wd_research_os` as the current main head.

## Why now

World Data research OS landed as migration 0046. The registry still said the head was 0045 and that 0046 was in progress.

## Scope

- In: registry head, 0046 state, the stale PR #12 note, and a short on-main status line.
- Out: code, migrations, Live deploy settings.

## Allowed paths

- `docs/migrations-reserved.md`
- `docs/agents/status.md`
- `docs/specs/migration-registry-head.md`

## Acceptance criteria

1. The registry says the current main head is `0046_wd_research_os`, revising `0045_pb_os_links`.
2. Row 0046 is marked on main.
3. The status note names Alembic head `0046_wd_research_os`.
4. No en dashes or em dashes.

## Test plan

- Read the two docs after the edit.
- `make check` on the branch.
