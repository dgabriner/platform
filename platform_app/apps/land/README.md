# Land Intelligence (land app)

Read only pages over the California Land Intelligence snapshot. Spec: `docs/specs/land-view.md`.

- `/land/` top 10 ranked and workbench groups (`group_key`), with `profile`, `sort`, `dir`, `group`, `status`, `county`, `max_drive`, `min_score` and `q` query args over exported columns.
- `/land/<parcel_key>` the property row and its dossier sections as plain text.
- `/land/map` points from the profile's `map_layers` GeoJSON (MapLibre, `LAND_MAP_STYLE_URL` or `MAP_STYLE_URL`).
- `/land/compare` Land's comparison sets (`?set=`) and an ad hoc side by side (`?ids=a,b`, up to 6).

The snapshot is a SQLite file at `LAND_SNAPSHOT_PATH`, opened with `mode=ro&immutable=1` per request. The app has no platform.db tables, no export, and computes no scores. Tests build a fake snapshot with `tests/fixtures/land/make_snapshot.py`; it follows Land's contract, `platform-snapshot.schema-v1.json` (copied here and in `tests/fixtures/land/schema-v1.json`), checked by `contract.py`.
