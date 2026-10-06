# App UI (HTMX, ECharts, MapLibre)

Shared page UI for every app. No build step; libraries are vendored under
`platform_app/core/static/vendor/` (HTMX, Apache ECharts, MapLibre GL JS).

## Helpers

- Jinja macros: `platform_app/core/templates/macros/{forms,tables,charts,maps}.html`
- Python: `platform_app.core.ui` (`form_str`, `require_write`, `htmx_redirect`, ...)
- CSRF: hidden `csrf_token` on forms, plus `X-CSRFToken` via `js/ui.js` for HTMX
- Roles: viewers see read-only pages; member and above get create/edit/delete forms

## Charts

Commodities and Portfolio can set `series_id` on a row. The page loads
`/api/v1/series/<id>/observations` (session auth) and draws an ECharts line chart.
`flask seed` (non-production) creates fake demo series with synthetic observations so
charts work without a FRED key. Tests never call the network.

## Maps

Real Estate shows a MapLibre map when `MAP_STYLE_URL` is set to a style JSON URL.
No paid tile key is hardcoded. Without it, the page shows the property table only.

## Generators

`flask new-app` home pages use the shared macros. `flask new-feature` also writes
`ui/<plural>.py` plus list/edit templates and `tests/test_<plural>_ui.py`.
