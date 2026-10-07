"""Search across the main table of every enabled app, in the current workspace (P3.5).

Each app opts in with a `search.py` module defining SOURCES, a list of SearchSource:

    SOURCES = [SearchSource(app="commodities", label="Commodities", model=Commodity,
                            columns=("name", "category", "notes"), title="name",
                            subtitle="category", endpoint="commodities.home",
                            scope="commodities:read")]

Core collects them with registry.collect("search", "SOURCES", enabled apps), so a disabled
app's rows never appear. Matching is a case-insensitive LIKE '%q%' over the listed text columns
(the same SQL on SQLite and Postgres), with %, _ and the escape character escaped so the query
is always literal text. Rows come from Model.scoped(): the current workspace only.

Token scopes: each source names its table's own read scope (the one its list and export
endpoints need). A request authenticated by a scoped API token only searches the sources whose
scope the token allows, so search:read alone opens no table. Session users (pages) search every
enabled source: the viewer role already lets them open every app page.
"""
from dataclasses import dataclass

from platform_app.core.extensions import db

MIN_QUERY = 2
MAX_QUERY = 100
PER_APP_LIMIT = 20
ESCAPE = "\\"


@dataclass(frozen=True)
class SearchSource:
    app: str            # owning app (must be the app the module lives in)
    label: str          # group heading on the results page
    model: type         # a WorkspaceScoped model
    columns: tuple      # text columns searched
    title: str          # column shown as the result title
    endpoint: str       # page each result links to (url_for endpoint)
    scope: str          # the table's own read scope, e.g. "holdings:read" (token requests)
    subtitle: str | None = None
    # When set, each hit links to url_for(endpoint, **{endpoint_id_arg: getattr(row, endpoint_id_attr)})
    endpoint_id_arg: str | None = None
    endpoint_id_attr: str = "id"

    def check(self):
        cols = (*self.columns, self.title, *([self.subtitle] if self.subtitle else []))
        if self.endpoint_id_arg:
            cols = (*cols, self.endpoint_id_attr)
        for c in cols:
            if c not in self.model.__table__.c:
                raise ValueError(f"search source {self.app}: {self.model.__name__} has no column {c!r}")
        if "workspace_id" not in self.model.__table__.c:
            raise ValueError(f"search source {self.app}: {self.model.__name__} is not workspace scoped")
        from platform_app.core.scopes import parse_scope
        resource, action = parse_scope(self.scope)
        if action != "read" or resource == "*":
            raise ValueError(f"search source {self.app}: scope must be a concrete <resource>:read, not {self.scope!r}")
        return self

    def allowed(self) -> bool:
        """False when this request uses a scoped API token that lacks the table's read scope."""
        from platform_app.core.auth.tokens import current_token
        tok = current_token()
        return tok is None or tok.allows(self.scope)


def escape_like(text: str) -> str:
    """Make `text` literal inside a LIKE pattern (escape character first)."""
    return (text.replace(ESCAPE, ESCAPE * 2).replace("%", ESCAPE + "%").replace("_", ESCAPE + "_"))


def normalize_query(q) -> str:
    return " ".join(str(q or "").split())[:MAX_QUERY]


def sources(app=None) -> list[SearchSource]:
    """Search sources of enabled apps, in manifest order. A source must belong to its app."""
    from platform_app.core import registry
    out = []
    for name in registry.enabled_names(app):
        for mod in registry.import_submodules(name, "search"):
            for src in getattr(mod, "SOURCES", None) or ():
                if src.app != name:
                    raise ValueError(f"apps/{name}/search.py registers a source for {src.app!r}")
                out.append(src.check())
    return out


def search_source(src: SearchSource, q: str, limit: int = PER_APP_LIMIT) -> tuple[list, bool]:
    """(rows, more) for one source in the current workspace; `more` means the cap was hit."""
    pattern = f"%{escape_like(q.lower())}%"
    t = src.model.__table__.c
    cond = db.or_(*(db.func.lower(t[c]).like(pattern, escape=ESCAPE) for c in src.columns))
    stmt = src.model.scoped().where(cond).order_by(t[src.title], t["id"]).limit(limit + 1)
    rows = db.session.execute(stmt).scalars().all()
    return rows[:limit], len(rows) > limit


def search(q, limit: int = PER_APP_LIMIT) -> list[dict]:
    """Groups of results for the current workspace: [{app, label, more, items: [...]}].

    Apps with no hits are left out. A query shorter than MIN_QUERY returns []."""
    from flask import url_for
    q = normalize_query(q)
    if len(q) < MIN_QUERY:
        return []
    groups = []
    for src in sources():
        if not src.allowed():
            continue  # a token without this table's read scope never sees its rows
        rows, more = search_source(src, q, limit)
        if not rows:
            continue
        items = []
        for r in rows:
            if src.endpoint_id_arg:
                url = url_for(src.endpoint, **{src.endpoint_id_arg: getattr(r, src.endpoint_id_attr)})
            else:
                url = url_for(src.endpoint)
            items.append({
                "id": r.id,
                "title": str(getattr(r, src.title) or ""),
                "subtitle": str(getattr(r, src.subtitle) or "") if src.subtitle else "",
                "url": url,
            })
        groups.append({"app": src.app, "label": src.label, "more": more, "items": items})
    return groups
