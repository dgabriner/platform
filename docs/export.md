# CSV export (P3.3)

Every app can download its main table as a CSV file. The rows always come from the current workspace only.

| App | Table | Page | API (token scope) |
|---|---|---|---|
| commodities | `cmd_commodities` | `/commodities/export` | `/api/v1/commodities/export` (`commodities:read`) |
| portfolio | `pf_holdings` | `/portfolio/holdings/export` | `/api/v1/holdings/export` (`holdings:read`) |
| realestate | `re_properties` | `/realestate/export` | `/api/v1/properties/export` (`properties:read`) |
| meals | `meal_recipes` | `/meals/recipes/export` | `/api/v1/recipes/export` (`recipes:read`) |
| projects | `pb_projects` | `/projects/projects/export` | `/api/v1/projects/export` (`projects:read`) |
| demo | `greetings` | `/greetings/export` | `/api/v1/greetings/export` (`greetings:read`) |

The main page of each app has an **Export CSV** button (the `export_link()` macro in `macros/tables.html`). For demo it is the greetings list on the home page. Reading greetings is public, but the export still needs a workspace role, so the button only shows to members. The generated demo products files are left alone because `tests/test_generator.py` checks they match the generator byte for byte.

## Rules
- **Who:** any member of the workspace who can see the table (viewer and up). Anonymous visitors are sent to the login page (pages) or get 401 (API). A signed-in user with no workspace gets 403.
- **Workspace:** rows come from `Model.scoped()`, so another workspace's rows never appear. A scoped `hdbt_` token exports its own workspace only; naming another workspace in `X-Workspace` gets 403.
- **Disabled apps:** an app left out of `ENABLED_APPS` registers no routes, so its export is 404 like the rest of it.
- **Columns:** each app lists a fixed set in `platform_app/apps/<app>/export.py`. Workspace ids and anything named like a hash, token, password or secret are refused by `core.export.check_columns`.
- **File name:** `<app>-<table>-<YYYY-MM-DD>.csv` (today in `DISPLAY_TZ`), sent as `Content-Disposition: attachment`, with `Cache-Control: no-store`.
- **Empty table:** the file still has the header row.
- **Formula injection:** a text cell gets a leading single quote (`'`) in front of its original text when it starts with a tab or a carriage return, or when its first character after any leading whitespace (spaces, tabs, CR, LF and other Unicode whitespace) is `=`, `+`, `-`, `@` or `|` (P3.6). So `" =HYPERLINK(...)"`, `"|cmd"`, `"  @x"` and the text `"-5"` are quoted, while `" plain"` is not. Numbers, booleans and dates are written by the exporter itself, so a negative number such as a longitude stays a number.
- **Format:** stdlib `csv`, UTF-8, streamed row by row. Booleans are `true` or `false`, dates are `YYYY-MM-DD`, timestamps are UTC ISO 8601 with a `Z`, empty values are blank.

## Adding export to a new app
1. Add `platform_app/apps/<app>/export.py` with `COLUMNS` and a `csv_response()` that calls `core.export.export_csv(Model, COLUMNS, app=..., table=...)`.
2. Add `GET <page prefix>/export` with `@requires_role("viewer")` in `views.py`, and `GET /api/v1/<resource>/export` with `@requires_role("viewer")` and `@requires_scope("<resource>:read")` in the API module.
3. Put `{{ export_link(url_for('<blueprint>.export_csv')) }}` next to the table heading.
4. Add the app to `SPECS` in `tests/test_app_exports.py`.

Example: `curl -H "Authorization: Bearer hdbt_..." -OJ http://localhost:5055/api/v1/holdings/export`
