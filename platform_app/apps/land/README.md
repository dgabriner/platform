# Land Intelligence (land app)

Read only pages over the California Land Intelligence snapshot. Spec: `docs/specs/land-view.md`.

- `/land/` top 10 and workbench groups, with `profile`, `sort`, `dir`, `group`, `status`, `county`, `max_drive`, `min_score` and `q` query args over exported columns.
- `/land/<property_id>` dossier, notes, decision, research tasks and listing history.
- `/land/map` pins from `map_points` (MapLibre, `LAND_MAP_STYLE_URL` or `MAP_STYLE_URL`).
- `/land/compare?ids=a,b` side by side, up to 6.

The snapshot is a SQLite file at `LAND_SNAPSHOT_PATH`, opened with `mode=ro&immutable=1` per request. The app has no platform.db tables, no API routes, no export, and computes no scores. Tests build a fake snapshot with `tests/fixtures/land/make_snapshot.py`; the tables it writes are described in `tests/fixtures/land/schema-v1.json`.
