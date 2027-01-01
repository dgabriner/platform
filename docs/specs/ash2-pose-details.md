# Spec: Ashtanga pose details and real photos

- **Requested by:** Danny   **Owner (builder):** Claude
- **App:** `ashtanga` (table prefix `ash_`), new setting `ASHTANGA_PHOTO_DIR`
- **Risk tier:** T2. One additive migration (0049), new packaged content, a CLI that downloads files when the operator allows it, intended test changes that move the pinned Alembic head. Running the download on a live host is Danny's call.
- **Date:** 2026-12-29   **Branch:** `ash2-pose-details`

## Outcome (one sentence, observable)

A signed-in user opens any pose and sees a real, credited photo of the pose (where a freely licensed one exists) beside the drawing, plus its drishti, how to, key cues, modifications and props, cautions, preparatory poses, benefits and common mistakes, all marked as draft guidance; the section walk shows the photo and drishti on each step.

## Source material

- The workbooks and the ash1 seed hold no drishti, modifications or cautions (checked). Details for all 153 poses are newly written draft guidance in the Mysore Ashtanga tradition, in `data/ashtanga_details_v1.json` (`content_status: draft-ai-authored`). Where lineages differ the `drishti_note` says so. It needs a qualified teacher's review.
- Photos: Wikimedia Commons first, Openverse (Flickr and other CC sources) as a second source. Only CC0, public domain, CC BY and CC BY-SA. Each candidate was looked at before it was listed. Up to four per pose in rank order; rank 2 and later are backups. Wikimedia photos are listed at a standard thumbnail width (960, 500 or 330 px, the largest below the original), because Wikimedia throttles other sizes. First list: 184 photos for 89 of the 153 poses, 60 of them with backups. Recorded in `data/ashtanga_photos_v1.json` with creator, licence, licence link and source page. Many advanced poses have no free photo and keep the drawing only.

## Design decisions

1. **No binaries in git.** The repo keeps only the photo list. `flask ashtanga fetch-photos` downloads each listed photo into `ASHTANGA_PHOTO_DIR` (default `instance/ashtanga_photos`, ignored by git) as `<sha256>.<ext>`.
2. **Live fetch is opt in.** The command refuses unless `--allow-network` is passed or `CONNECTOR_ALLOW_NETWORK` is on. https only, a plain User-Agent, at most 5 MB read, and the bytes must be JPEG, PNG or WebP (checked by content, not headers). On HTTP 429 it waits (the host's `Retry-After`, else 20 s and 40 s, never over 120 s) and tries twice more; `--pause` (default 1 s) spaces the downloads. A failure is recorded on the row and the next ranked photo is used. Safe to repeat: a run that ends with failures says to run it again later.
3. **Served like the drawings.** `/ashtanga/photos/<id>` uses `reference_access`, serves only a stored file whose name matches `<sha256>.<ext>` inside the folder, with `nosniff`, a sandbox CSP and an ETag. Readers never contact Wikimedia or Flickr; only the credit links point there.
4. **Credits.** Every photo shows creator, licence (linked) and source. A photo of the base pose used for a variant says so.
5. **Two new tables, not new pose columns.** `ash_pose_details` (one per pose, own review status, list fields as JSON) and `ash_pose_photos` (many per pose, rank, licence, fetch state, `hidden` so an editor can remove a wrong photo). Shared reference content like the other `ash_` tables: no `workspace_id`.
6. **Same loader rules as ash1.** `flask ashtanga load` (and the owner Load button, and `seed()`) loads details and photos after the main seed: validate first, write nothing on a problem, insert only, `--refresh` rewrites only rows still marked draft.

## Acceptance criteria

1. Packaged details cover every seed pose; drishti keys are from the fixed list; no en or em dashes; every photo is https with an allowed licence (test_extras).
2. Bad details or photo rows (unknown pose, bad drishti, NC or ND licence, http link, duplicate rank, credentials in a URL) are reported and nothing is written.
3. A second load creates nothing; `--refresh` keeps a reviewed detail row.
4. Fetch stores real images, refuses non-images and oversized bodies, records failures, skips stored photos on a second run; the CLI refuses without network permission. No test touches the network.
5. Pose page shows the lead photo with credit, backups under More photos with their match note, drishti, and every non-empty guide list; preparatory slugs link to the pose. Section walk shows a photo thumbnail and drishti per step.
6. Photo route: 200 with safe headers, 304 on `If-None-Match`, 404 for hidden, missing, unknown or tampered file names; sign in needed unless `ASHTANGA_PUBLIC`.
7. Migration 0049 is the single head on 0048, additive, round trips, and the schema refuses a bad rank or match (tests/test_migration_0049.py).

## Test changes (tier 2, intended)

Eight migration tests pin the single Alembic head. Each now pins `0049_ash_pose_details` with a `test-change` comment: tests/test_migration_0024.py, 0038, 0040, 0041, 0042, 0043, 0046, 0048. Their other assertions are unchanged.

## Deployment (nothing is deployed by this change)

1. Merge; `flask db upgrade` creates the two tables.
2. `flask --app wsgi ashtanga load` (or the owner Load button) adds the details and photo list. Insert only.
3. `flask --app wsgi ashtanga fetch-photos --allow-network` downloads the photos into `ASHTANGA_PHOTO_DIR`. If some downloads fail (rate limits), run it again later, with a larger `--pause` if needed. Back that folder up with the instance folder, or rerun the command.
4. Rollback: unmerge; the tables and the folder are harmless when unused.

## Risks and follow-ups

- All guidance is unreviewed. Shortest or least certain entries: Virancyasana A1 to B2, Dighasana B, Eka Pada Bakasana B, Astavakrasana B, Urdhva Kukkutasana C, Kapotasana B, the headstand variants, Baddha Konasana C, Pascimottanasana B and C letters, some Primary vinyasa counts.
- Photo matches were judged by eye from small previews; an editor can hide a wrong one in the admin (Ashtanga, Pose photos).
- Follow-ups: owner button for the photo fetch, editing the guide lists in the admin, photos for poses that have none (for example a teacher's own photos).
