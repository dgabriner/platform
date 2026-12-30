# Ashtanga (ashtanga app)

Series, ordered sequences and an asana library with Sanskrit and English names, at `/ashtanga/`. Spec: `docs/specs/ash1-ashtanga-module.md`. The content is a draft transcribed from workbooks and is marked as such on every page.

## Pages

- `/ashtanga/` home: series cards, search, the draft notice
- `/ashtanga/series/<slug>` a series with its sections and numbered pose tiles
- `/ashtanga/series/<slug>/<section>` the guided, ordered walk through one section
- `/ashtanga/poses` the Asana Library (`?q=` name, `?series=`), live search with HTMX
- `/ashtanga/poses/<slug>` one pose and every step that uses it
- `/ashtanga/assets/<key>.svg` an illustration, access checked
- `/ashtanga/photos/<id>` a downloaded, freely licensed pose photo, access checked
- `/ashtanga/about` what the content is and is not

## Data

Five `ash_` tables (migration `0048_ash_ashtanga`): `ash_series`, `ash_sections`, `ash_poses`, `ash_assets`, `ash_positions`. They are shared reference content and have no `workspace_id` on purpose. Personal data (journal, custom sequences, progress) will be separate workspace scoped tables. See `models/content.py`.

Content lives in `data/ashtanga_seed_v1.json` and `assets/svg/` (148 SVGs, each with a SHA-256 in the JSON).

Pose details (drishti, how to, cues, modifications, cautions, preparatory poses, benefits, common mistakes) live in `data/ashtanga_details_v1.json` and load into `ash_pose_details` (migration `0049_ash_pose_details`). Freely licensed photos are listed in `data/ashtanga_photos_v1.json` (source page, creator, licence, rank; rank 2+ are backups) and load into `ash_pose_photos`. Spec: `docs/specs/ash2-pose-details.md`. The photo files are not in git:

```
flask ashtanga fetch-photos --allow-network   # download listed photos into ASHTANGA_PHOTO_DIR (default instance/ashtanga_photos)
```

It is safe to repeat (stored photos are skipped), checks every file is a real JPEG, PNG or WebP under 5 MB, and records failures so the next ranked photo is shown. Wikimedia throttles bursts (HTTP 429): the command waits and retries, `--pause 2` spaces downloads further, and a second run picks up what failed. To remove a wrong photo, tick Hidden in the admin (Ashtanga, Pose photos).

```
flask ashtanga check            # validate the seed and illustrations, write nothing
flask ashtanga load             # insert missing rows; safe to repeat
flask ashtanga load --refresh   # also rewrite rows still marked draft; reviewed rows are kept
flask ashtanga stats            # row counts and review status
```

On a host with no shell, the platform owner can press Load the draft content on the empty `/ashtanga/` page (same insert only load).

To add a series, add rows to a seed file (series, sections, positions, and any new poses or assets) and run `load`. Existing rows are never overwritten by a plain load. To correct a row, edit it in the admin (Ashtanga menu) and set its review status past `draft` so a refresh leaves it alone.

## Access

Reference pages need a signed-in user (any role, no workspace needed). `ASHTANGA_PUBLIC=1` opens them to anonymous readers. Pages always carry `noindex`. Use `access.reference_access` for reference pages and `access.private_access` (signed in plus a current workspace) for anything personal.

## Tests

`platform_app/apps/ashtanga/tests/` (content, loader, views, admin, CLI) and `tests/test_migration_0048.py`.
