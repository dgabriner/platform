# Search (P3.5)

One search box in the nav finds rows in the main table of every enabled app, in the current workspace.

- **Page:** `/search?q=...`, results grouped by app. The nav box shows for signed-in users who have a workspace.
- **API:** `GET /api/v1/search?q=...` returns `{"query": ..., "results": [{"app", "label", "more", "items": [{"id", "title", "subtitle", "url", "type"}]}]}`. `type` is the source label (Commodities, Holdings, Listings, Meals, Projects, Tasks, Theses, Claims, Evidence, Series, News, Greetings). A scoped `hdbt_` token needs `search:read` (or a wildcard such as `*:read`) and only ever searches its own workspace. It also only gets rows from tables whose own read scope it holds (the scope column below, the same scopes the list and export endpoints use), so `search:read` alone returns `{"results": []}` with a 200.
- **Who:** viewer role or higher. Anonymous visitors go to the login page (pages) or get 401 (API); a signed-in user with no workspace gets 403. Signed-in users on the page (and session calls to the API) search every enabled app, because the viewer role already opens every app page.

| App | Table | Columns searched | Result links to | Token scope |
|---|---|---|---|---|
| commodities | `cmd_commodities` | name, category, unit, series_key, notes | `/commodities/<id>` | `commodities:read` |
| portfolio | `pf_holdings` | symbol, name, account, notes | `/portfolio/holdings/<id>` | `holdings:read` |
| realestate | `re_properties` | name, address, county, state, notes | `/realestate/<id>` | `properties:read` |
| meals | `meal_recipes` | name, tags, ingredients | `/meals/recipes/<id>` | `recipes:read` |
| projects | `pb_projects` | name, status, description | `/projects/<id>` | `projects:read` |
| projects | `pb_tasks` | title, status, notes | `/projects/<project_id>#task-<id>` | `tasks:read` |
| demo | `greetings` | name, message | `/` | `greetings:read` |
| worlddata | `wd_theses` | title, summary, status, domain | `/worlddata/theses/<id>` | `worlddata:read` |
| worlddata | `wd_claims` | text, kind, expected_effect | `/worlddata/theses/<thesis_id>` | `worlddata:read` |
| worlddata | `wd_evidence` | title, body, stance, source_type | `/worlddata/theses/<thesis_id>` | `worlddata:read` |
| worlddata | `wd_series_links` joined to `series` | series title, external_id, source, plus the link role | `/worlddata/theses/<thesis_id>` | `worlddata:read` |
| worlddata | `wd_news_items` | title, summary | `/worlddata/news/#news-<id>` | `worlddata:read` |

## Rules
- **Matching:** `lower(column) LIKE '%q%'` over the listed columns, the same SQL on SQLite and Postgres. Spaces in `q` are trimmed and collapsed.
- **Wildcards are literal:** `%`, `_` and the escape character `\` in the query are escaped (`ESCAPE '\'`), so `%%` finds only text that contains `%%`, never every row.
- **Length:** at least 2 characters (shorter: the page shows a hint, the API answers 422), at most 100.
- **Cap:** at most 20 rows per source (each SearchSource group), ordered by title. `more` is true when that source had more matches. An app with several sources (World Data theses, claims, evidence) can return up to 20 rows for each.
- **Scope:** rows come from `Model.scoped()`, so only the current workspace. Sources are collected only from enabled apps, so a disabled app's rows never appear.
- **Known limits (Reviewer Lows, no code change):** on SQLite, `lower()` only folds ASCII letters, so `École` and `école` do not match each other there (Postgres folds them unless the database uses the C locale). Repeated spaces in a query are collapsed to one, so `a  b` searches for `a b` and text with two spaces in a row does not match it.
- **No index or migration:** the tables are small per workspace and `workspace_id` is already indexed. If search gets slow, add indexes (or Postgres trigram or full text search) in a separate reviewed change.

## Adding an app
Add `platform_app/apps/<app>/search.py`:

```python
from platform_app.apps.<app>.models.thing import Thing
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="<app>", label="Things", model=Thing, columns=("name", "notes"),
                        title="name", subtitle="notes", endpoint="<app>.home",
                        scope="things:read")]
```

`scope` is the table's own read scope (the one its list endpoint declares). Optional `endpoint_id_arg` (and `endpoint_id_attr`, default `id`) deep-links each hit to a detail route, for example `endpoint="worlddata.thesis_detail", endpoint_id_arg="item_id"`. `anchor_attr` and `anchor_prefix` append `#prefix<id>` (tasks and news). A join source sets `join_relation` and `join_columns` and reads the title from the related row (`title_on_join`). An app may register several SOURCES (World Data: theses, claims, evidence, series, news; Projects: projects and tasks). Then add the app to `SPECS` and `ALL_READ` in `tests/test_search.py`, to `TABLES` in `tests/test_search_token_scopes.py` when the scope is new, and to `test_sources_cover_every_app_main_table`.
