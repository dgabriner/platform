"""Search across enabled apps, in the current workspace (P3.5, plus direct links).

Each app opts in with a `search.py` module defining SOURCES, a list of SearchSource:

    SOURCES = [SearchSource(app="commodities", label="Commodities", model=Commodity,
                            columns=("name", "category", "notes"), title="name",
                            subtitle="category", endpoint="commodities.detail",
                            endpoint_id_arg="item_id", scope="commodities:read")]

Core collects them with registry.collect("search", "SOURCES", enabled apps), so a disabled
app's rows never appear. Matching is a case-insensitive LIKE '%q%' over the listed text columns
(the same SQL on SQLite and Postgres), with %, _ and the escape character escaped so the query
is always literal text. Rows come from Model.scoped(): the current workspace only. Each source
is one query, capped, so SQLite and Postgres do the same work.

A source may join one related row (for example a workspace series link joined to the global
series title) and may append a URL anchor. Each hit carries a type label (the source label)
and a direct link.

Token scopes: each source names its table's own read scope (the one its list and export
endpoints need). A request authenticated by a scoped API token only searches the sources whose
scope the token allows, so search:read alone opens no table. Session users (pages) search every
enabled source: the viewer role already lets them open every app page.
"""
from dataclasses import dataclass

from sqlalchemy.orm import contains_eager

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
    # Optional join: match and display text from a related model (still one workspace row).
    join_fk: str | None = None
    join_relation: str | None = None
    join_columns: tuple = ()
    title_on_join: bool = False
    subtitle_on_join: bool = False
    # Optional in-page anchor, appended as #{anchor_prefix}{row.anchor_attr}
    anchor_attr: str | None = None
    anchor_prefix: str = ""

    def check(self):
        cols = tuple(self.columns)
        if not self.title_on_join:
            cols = (*cols, self.title)
        if self.subtitle and not self.subtitle_on_join:
            cols = (*cols, self.subtitle)
        if self.endpoint_id_arg:
            cols = (*cols, self.endpoint_id_attr)
        if self.anchor_attr:
            cols = (*cols, self.anchor_attr)
        for c in cols:
            if c not in self.model.__table__.c:
                raise ValueError(f"search source {self.app}: {self.model.__name__} has no column {c!r}")
        if self.join_relation or self.join_columns or self.title_on_join or self.subtitle_on_join:
            if not self.join_fk or self.join_fk not in self.model.__table__.c:
                raise ValueError(f"search source {self.app}: join_fk {self.join_fk!r} is not a column")
            if not self.join_relation or not hasattr(self.model, self.join_relation):
                raise ValueError(f"search source {self.app}: missing join relation {self.join_relation!r}")
            rel = getattr(self.model, self.join_relation)
            target = rel.property.mapper.class_
            for c in self.join_columns:
                if c not in target.__table__.c:
                    raise ValueError(f"search source {self.app}: join has no column {c!r}")
            if self.title_on_join and self.title not in target.__table__.c:
                raise ValueError(f"search source {self.app}: join has no title column {self.title!r}")
            if self.subtitle_on_join and self.subtitle and self.subtitle not in target.__table__.c:
                raise ValueError(f"search source {self.app}: join has no subtitle column {self.subtitle!r}")
        if not self.columns and not self.join_columns:
            raise ValueError(f"search source {self.app}: needs at least one text column")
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


def _like(column, pattern):
    return db.func.lower(column).like(pattern, escape=ESCAPE)


def search_source(src: SearchSource, q: str, limit: int = PER_APP_LIMIT) -> tuple[list, bool]:
    """(rows, more) for one source in the current workspace; `more` means the cap was hit.

    One SELECT with a limit, the same shape on SQLite and Postgres. A join (series title on a
    workspace link, for example) is still one query."""
    pattern = f"%{escape_like(q.lower())}%"
    t = src.model.__table__.c
    likes = [_like(t[c], pattern) for c in src.columns]
    stmt = src.model.scoped()
    if src.join_relation:
        rel = getattr(src.model, src.join_relation)
        joined = rel.property.mapper.class_.__table__.c
        stmt = stmt.join(rel).options(contains_eager(rel))
        likes.extend(_like(joined[c], pattern) for c in src.join_columns)
        order_col = joined[src.title] if src.title_on_join else t[src.title]
    else:
        order_col = t[src.title]
    cond = likes[0] if len(likes) == 1 else db.or_(*likes)
    stmt = stmt.where(cond).order_by(order_col, t["id"]).limit(limit + 1)
    rows = db.session.execute(stmt).scalars().unique().all()
    return rows[:limit], len(rows) > limit


def _text(src: SearchSource, row, name: str, on_join: bool) -> str:
    obj = getattr(row, src.join_relation) if on_join else row
    return str(getattr(obj, name) or "") if obj is not None else ""


def _item_url(src: SearchSource, row) -> str:
    from flask import url_for
    if src.endpoint_id_arg:
        url = url_for(src.endpoint, **{src.endpoint_id_arg: getattr(row, src.endpoint_id_attr)})
    else:
        url = url_for(src.endpoint)
    if src.anchor_attr:
        url += f"#{src.anchor_prefix}{getattr(row, src.anchor_attr)}"
    return url


def search(q, limit: int = PER_APP_LIMIT) -> list[dict]:
    """Groups of results for the current workspace: [{app, label, more, items: [...]}].

    Each item has a type label and a direct url. Apps with no hits are left out.
    A query shorter than MIN_QUERY returns []."""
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
            items.append({
                "id": r.id,
                "type": src.label,
                "title": _text(src, r, src.title, src.title_on_join),
                "subtitle": _text(src, r, src.subtitle, src.subtitle_on_join) if src.subtitle else "",
                "url": _item_url(src, r),
            })
        groups.append({"app": src.app, "label": src.label, "more": more, "items": items})
    return groups
