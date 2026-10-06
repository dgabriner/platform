# Search (P3.5)

One search box in the nav finds rows in the main table of every enabled app, in the current workspace.

- **Page:** `/search?q=...`, results grouped by app. The nav box shows for signed-in users who have a workspace.
- **API:** `GET /api/v1/search?q=...` returns `{"query": ..., "results": [{"app", "label", "more", "items": [{"id", "title", "subtitle", "url"}]}]}`. A scoped `hdbt_` token needs `search:read` (or a wildcard such as `*:read`) and only ever searches its own workspace.
- **Who:** viewer role or higher. Anonymous visitors go to the login page (pages) or get 401 (API); a signed-in user with no workspace gets 403.

| App | Table | Columns searched | Result links to |
|---|---|---|---|
| commodities | `cmd_commodities` | name, category, unit, series_key, notes | `/commodities/` |
| portfolio | `pf_holdings` | symbol, name, account, notes | `/portfolio/` |
| realestate | `re_properties` | name, address, county, state, notes | `/realestate/` |
| meals | `meal_recipes` | name, tags, ingredients | `/meals/` |
| projects | `pb_projects` | name, status, description | `/projects/` |
| demo | `greetings` | name, message | `/` |

## Rules
- **Matching:** `lower(column) LIKE '%q%'` over the listed columns, the same SQL on SQLite and Postgres. Spaces in `q` are trimmed and collapsed.
- **Wildcards are literal:** `%`, `_` and the escape character `\` in the query are escaped (`ESCAPE '\'`), so `%%` finds only text that contains `%%`, never every row.
- **Length:** at least 2 characters (shorter: the page shows a hint, the API answers 422), at most 100.
- **Cap:** at most 20 rows per app, ordered by title. `more` is true when an app had more matches.
- **Scope:** rows come from `Model.scoped()`, so only the current workspace. Sources are collected only from enabled apps, so a disabled app's rows never appear.
- **No index or migration:** the tables are small per workspace and `workspace_id` is already indexed. If search gets slow, add indexes (or Postgres trigram or full text search) in a separate reviewed change.

## Adding an app
Add `platform_app/apps/<app>/search.py`:

```python
from platform_app.apps.<app>.models.thing import Thing
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="<app>", label="Things", model=Thing, columns=("name", "notes"),
                        title="name", subtitle="notes", endpoint="<app>.home")]
```

Then add the app to `SPECS` in `tests/test_search.py` and to `test_sources_cover_every_app_main_table`.
