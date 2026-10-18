"""/api/v1/search?q=: rows of every enabled app's main table in the current workspace (P3.5).

Viewer role or higher; a scoped token needs search:read and searches its own workspace only.
Case-insensitive, LIKE wildcards in q are literal, at least 2 characters, at most 20 rows per
source (`more` is true when that source had more)."""
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_role, requires_scope
from platform_app.core.search import MAX_QUERY, MIN_QUERY, normalize_query, search

blp = Blueprint("search_api", __name__, url_prefix="/api/v1/search",
                description="Search the main table of every enabled app in the current workspace "
                            "(viewer; token scope: search:read)")


class SearchQuerySchema(Schema):
    q = fields.String(required=True, validate=validate.Length(min=MIN_QUERY, max=MAX_QUERY),
                      metadata={"description": f"Text to find, {MIN_QUERY} to {MAX_QUERY} characters"})


class SearchItemSchema(Schema):
    id = fields.Integer()
    type = fields.String()
    title = fields.String()
    subtitle = fields.String()
    url = fields.String()


class SearchGroupSchema(Schema):
    app = fields.String()
    label = fields.String()
    more = fields.Boolean()
    items = fields.List(fields.Nested(SearchItemSchema))


class SearchResultSchema(Schema):
    query = fields.String()
    results = fields.List(fields.Nested(SearchGroupSchema))


@blp.get("")
@blp.doc(security=BEARER)
@blp.arguments(SearchQuerySchema, location="query")
@blp.response(200, SearchResultSchema)
@requires_role("viewer")
@requires_scope("search:read")
def search_rows(args):
    """Search the current workspace, results grouped by app."""
    q = normalize_query(args["q"])
    if len(q) < MIN_QUERY:
        abort(422, message=f"q needs at least {MIN_QUERY} characters besides spaces")
    return {"query": q, "results": search(q)}
