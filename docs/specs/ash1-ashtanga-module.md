# Spec: Ashtanga module (`/ashtanga/`)

Extended by `docs/specs/ash2-pose-details.md` (pose details and licensed photos).

- **Requested by:** Danny   **Owner (builder):** Claude
- **App:** new app `ashtanga` (table prefix `ash_`), config flag `ASHTANGA_PUBLIC`
- **Risk tier:** T2. One additive migration (0048), a new app, intended test changes that move the pinned Alembic head. Turning on `ASHTANGA_PUBLIC` on a live host is a deploy setting (T3) and is not part of this change.
- **Date:** 2026-12-28   **Branch:** `ash1-ashtanga-module`

## Outcome (one sentence, observable)

A signed-in user opens `/ashtanga/`, picks Primary, Intermediate or Advanced A, walks each section as an ordered, illustrated sequence, and finds any pose in the Asana Library by its Sanskrit or English name, from a phone or a desktop, with the content clearly marked as draft.

## Source material

`ashtanga_platform_seed` (draft, transcribed from three practice workbooks, not a verified curriculum): 3 series, 15 sections, 293 ordered positions (98 / 102 / 93), 153 named poses, 148 original schematic SVGs with SHA-256 checksums. Packaged unchanged as `platform_app/apps/ashtanga/data/ashtanga_seed_v1.json` and `assets/svg/`. The supplied `postgres_staging.sql` was not used: the schema follows Platform's models and Alembic, and the JSON is the source of truth.

## Scope

In:
- Series home, series page (sections with ordered pose tiles), section page (the guided walk: filmstrip, numbered steps, chips for vinyasa count, breath, hold, side), Asana Library with live search, pose detail with every place the pose is used, an About page.
- Normalized content model: `ash_series`, `ash_sections`, `ash_poses`, `ash_assets`, `ash_positions`. A pose is stored once and reused by every position that points at it.
- Idempotent loader with validation, `flask ashtanga check|load|stats`, a `seed()` hook (no `starter_data()` hook, so `flask starter-data` keeps its default order), owner admin views for review and correction.
- Access: reference pages for signed-in users, optional public reading behind `ASHTANGA_PUBLIC`, an access checked illustration route.

Out (non-goals, designed for but not built): guided practice mode with timing and breath cues, personal practice journal, custom sequences, progression tracking, additional advanced series, an API, CSV export, global nav search, teacher review workflow beyond a status field.

## Design decisions

1. **Reference content is global, not workspace scoped.** AGENTS.md says every app table has `workspace_id`. These five tables are shared reference content like core `series` (which is global and platform-owner-write). Putting a copy of the curriculum in every workspace would make corrections impossible to keep in step. Anything a person writes (journal, custom sequences, progress) is not reference content: it will be `WorkspaceScoped` and also keyed to the user, behind `access.private_access`. No table in this change holds personal data.
2. **Visibility.** Default: any signed-in user, any role, no workspace needed. `ASHTANGA_PUBLIC=1` opens reference pages to anonymous readers. Default is off because the content is draft and the site is a test site. Pages and illustrations always send `X-Robots-Tag: noindex, nofollow`.
3. **Illustrations are served by a route, not a static path,** so they follow the same access rule as the pages. The route serves only a registered asset key, checks the stored path stays inside the assets folder, sends `Content-Security-Policy: default-src 'none'; sandbox`, `nosniff` and an ETag from the file checksum. SVGs render through `<img>`, which cannot run script. The loader also refuses any SVG containing script, handlers, external links or entities.
4. **Loading is not a migration.** Migration 0048 creates tables only. Content loads with `flask ashtanga load` (or the owner button) so a correction to the seed never needs a new migration. Default load is insert only (a row that exists is left alone). `--refresh` rewrites only rows still marked `draft`; a row moved to `in_review` or `reviewed` is never touched. The whole seed is validated first and a bad seed writes nothing.
5. **Null means unknown.** Vinyasa count, breath, hold and side that the workbook did not encode stay NULL and are not shown. Check constraints allow only inhale/exhale, left/right and positive counts.
6. **Stable keys.** Series, poses and assets keep the seed ids as slugs and keys; positions keep `source_key` such as `primary:sun-a:01`. These are the idempotency keys and the URL keys, so a later series is added by adding rows.
7. **Search** folds diacritics and punctuation (`Paścimottānāsana` to `pascimottanasana`) and also keeps a looser key without `h` and doubled letters, so `paschimottanasana` finds it. Every word must match. Wildcard characters never reach the database as wildcards. Works the same on SQLite and Postgres (plain `LIKE` on stored keys).
8. **Look.** Extends `base.html`, keeps the platform copper accent and warm paper, adds one sage secondary taken from the drawings and a system serif for Sanskrit names. No webfonts, no CDN, no inline scripts, no new dependency. HTMX (already vendored) drives live search; the form works without it.

## Acceptance criteria

1. `GET /ashtanga/` signed out redirects to sign in; signed in as viewer, member, admin, owner, or with no workspace, returns 200 (test_views).
2. With `ASHTANGA_PUBLIC` on, every reference page and illustration is readable signed out, and `private_access` still refuses signed out users and users without a workspace.
3. The loader creates exactly 3 series, 15 sections, 148 assets, 153 poses, 293 positions; a second run creates and updates nothing; a bad seed writes nothing; `--refresh` keeps `reviewed` rows (test_content).
4. Every position of every section runs 1..n with no gaps; every position has a pose; every pose has a registered, checksum-correct, script-free SVG (test_content).
5. The section page lists steps in order and shows Start, Vinyasa, breath, hold and side only where encoded.
6. Library search finds a pose by Sanskrit name with or without diacritics, by English name, by a spelling variant, by several words; unknown text shows an empty state; the series filter narrows; wildcards are literal.
7. Pose detail lists every position that uses the pose, in series, section and step order, with neighbours.
8. The illustration route refuses unregistered keys, odd keys and a stored path outside the folder; answers 304 to `If-None-Match`; sends the safe headers.
9. Migration 0048 is the single head on 0046, round trips on SQLite, adds only `ash_` tables, and the schema rejects duplicate slots and bad values (tests/test_migration_0048.py).
10. `make check` passes; `flask db check` is clean; no cross-app imports; no existing test changed except the Alembic head pins.

## Test changes (tier 2, intended)

Seven existing migration tests pin the single Alembic head (`0046_wd_research_os`). Each now pins `0048_ash_ashtanga` and carries a `test-change` comment: tests/test_migration_0024.py, 0038, 0040, 0041, 0042, 0043, 0046. Their other assertions are unchanged.

## Migration

`0048_ash_ashtanga`, revises `0046_wd_research_os` (the current main head; `0047_brk_negotiations` sits earlier in the chain under 0042). Additive: five new tables, no alteration or drop, so the previous release keeps working on an upgraded database. Downgrade drops the five tables.

## Deployment (nothing is deployed by this change)

1. Merge through the normal review path. `deploy/dreamhost/update.sh` runs `flask db upgrade`, which creates the tables.
2. Load the content once on the host: `flask --app wsgi ashtanga load`, or, with no shell, sign in as the platform owner and press Load the draft content on the empty `/ashtanga/` page (POST `/ashtanga/load`, owner only, CSRF checked, insert only). Safe to repeat. Until then `/ashtanga/` shows an empty state and the home card says nothing is loaded. Never use `flask seed` on the server.
3. Visibility stays signed in only. `ASHTANGA_PUBLIC=1` is Danny's call (T3).
4. Rollback: unmerge, or leave the tables (unused tables are harmless). `ENABLED_APPS` without `ashtanga` hides the module; the tables stay.

## Risks and open questions

- Content is unreviewed. Sanskrit spellings, variations, sides, vinyasa counts, breath and lineage conventions need a qualified teacher. The pages say so on every screen.
- 153 poses are "source named records", not 153 canonical asanas: return steps and alternates are separate records (`Pascimottanasana`, `A`, `B`, `C`). Merging or linking variants is a later editorial pass.
- Postgres was not run on the authoring machine (Windows, no Postgres). The queries use only portable constructs and CI covers the Postgres pass.
- Not in global nav search: core search sources require a workspace scoped model. A small core change would let global reference tables join; left for a later change.

## Follow-ups (each its own branch)

1. Guided practice mode: one step at a time, breath cues, optional timer, using the same positions.
2. Practice journal (`ash_journal_entries`, WorkspaceScoped plus `user_id`), then progression tracking on top of it.
3. Custom sequences (`ash_user_sequences` and items pointing at `ash_poses`).
4. Review workflow: reviewer notes and a reviewed-by field; export the corrections back to a seed file.
5. Advanced B and later series as new seed files and rows.
6. Read only JSON API and global search hook.
