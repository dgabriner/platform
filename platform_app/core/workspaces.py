"""Current workspace and workspace roles.

Resolution (lazily, once per request, the first time something asks for it):

* Signed-in user: the `X-Workspace` header (workspace id or slug) if sent, which must name a
  workspace the user belongs to (else 403); otherwise the workspace stored in the session by
  the switcher (`session["workspace_id"]`); otherwise the user's first workspace (oldest
  membership). A user with no membership has no current workspace and fails every role check.
* Scoped API token (hdbt_...): always the token's workspace. Sending X-Workspace for another
  workspace answers 403. The role is the owner's role there: a user's membership role, or a
  service account's role ceiling.
* Anonymous visitor: the default workspace (public pages keep working); naming any other
  workspace in the header asks the client to sign in.

Roles form a ladder, viewer < member < admin < owner: requiring "member" admits members, admins
and owners. The pre-workspace names are accepted as aliases (owner -> owner, staff -> member,
driver -> viewer).
"""
from flask import abort, has_request_context, make_response, request, session
from sqlalchemy import false

from platform_app.core.extensions import db
from platform_app.core.models.workspace import (
    DEFAULT_WORKSPACE_SLUG, WORKSPACE_ROLES, Membership, Workspace,
)

HEADER = "X-Workspace"
SESSION_KEY = "workspace_id"
_ENV_KEY = "platform_app.workspace"          # per-request cache: (workspace_id, role)
_DENIED_KEY = "platform_app.workspace_denied"  # set when this request's workspace was refused
LEGACY_ROLES = {"owner": "owner", "staff": "member", "driver": "viewer"}
RANK = {r: i for i, r in enumerate(WORKSPACE_ROLES)}


# --- roles ------------------------------------------------------------------------------
def normalize_role(role: str) -> str:
    role = (role or "").strip().lower()
    role = LEGACY_ROLES.get(role, role) if role not in RANK else role
    if role not in RANK:
        raise ValueError(f"Unknown role {role!r}; use one of {', '.join(WORKSPACE_ROLES)}")
    return role


def role_at_least(role: str | None, minimum: str) -> bool:
    return role in RANK and RANK[role] >= RANK[normalize_role(minimum)]


# --- lookups ----------------------------------------------------------------------------
def default_workspace() -> Workspace | None:
    return db.session.execute(db.select(Workspace).filter_by(slug=DEFAULT_WORKSPACE_SLUG)).scalar()


def ensure_default_workspace() -> Workspace:
    ws = default_workspace()
    if ws is None:
        ws = Workspace(slug=DEFAULT_WORKSPACE_SLUG, name="Default workspace")
        db.session.add(ws)
        db.session.flush()
    return ws


def _is_bot(user) -> bool:
    return bool(getattr(user, "is_service_account", False))


def memberships_of(user) -> list[Membership]:
    if user is None or not getattr(user, "id", None) or _is_bot(user):
        return []
    return db.session.execute(
        db.select(Membership).filter_by(user_id=user.id).order_by(Membership.id)).scalars().all()


def membership(user, workspace) -> Membership | None:
    ws_id = getattr(workspace, "id", workspace)
    if user is None or ws_id is None or _is_bot(user):
        return None
    return db.session.execute(db.select(Membership).filter_by(user_id=user.id, workspace_id=ws_id)).scalar()


def set_membership(user, workspace, role: str) -> Membership:
    """Add the user to the workspace, or change their role there (does not commit)."""
    role = normalize_role(role)
    m = membership(user, workspace)
    if m is None:
        m = Membership(user=user, workspace=workspace, role=role)
        db.session.add(m)
    else:
        m.role = role
    return m


def owner_count(workspace, excluding: Membership | None = None) -> int:
    stmt = db.select(db.func.count(Membership.id)).where(
        Membership.workspace_id == workspace.id, Membership.role == "owner")
    if excluding is not None and excluding.id is not None:
        stmt = stmt.where(Membership.id != excluding.id)
    return db.session.execute(stmt).scalar()


def scoped_tables() -> list:
    """Tables that carry a workspace_id column (workspace-owned data)."""
    return [t for t in db.metadata.sorted_tables if "workspace_id" in t.c and t.name != "memberships"]


def rows_in_workspace(workspace) -> dict:
    out = {}
    for t in scoped_tables():
        n = db.session.execute(db.select(db.func.count()).select_from(t).where(t.c.workspace_id == workspace.id)).scalar()
        if n:
            out[t.name] = n
    return out


# --- the current workspace --------------------------------------------------------------
def _find(mems, key):
    key = str(key).strip()
    for m in mems:
        if str(m.workspace_id) == key or m.workspace.slug == key:
            return m
    return None


def _deny(response_or_code, **kwargs):
    """Record that this request's workspace was refused, then abort. The refusal is not cached
    as a workspace, so every normal lookup keeps raising; only the safe_* lookups (used while
    rendering pages, including the error page) see the flag and return None."""
    request.environ[_DENIED_KEY] = True
    abort(response_or_code, **kwargs)


def resolve_request_workspace():
    """Work out (workspace_id, role) for this request and cache it. Raises 403 (or the login
    response for anonymous clients) when the X-Workspace header names a workspace the client
    may not use."""
    from flask_login import current_user

    from platform_app.core.extensions import login_manager
    from platform_app.core.auth.tokens import current_token
    header = request.headers.get(HEADER, "").strip()
    tok = current_token()
    if tok is not None:
        if header and header not in (str(tok.workspace_id), tok.workspace.slug):
            _deny(403, description="This token is pinned to another workspace.")
        request.environ[_ENV_KEY] = (tok.workspace_id, token_role(tok))
        return None
    if current_user.is_authenticated:
        mems = memberships_of(current_user)
        if header:
            m = _find(mems, header)
            if m is None:
                _deny(403, description=f"You are not a member of workspace {header!r}.")
        else:
            m = _find(mems, session.get(SESSION_KEY, "")) if session.get(SESSION_KEY) else None
            m = m or (mems[0] if mems else None)
        request.environ[_ENV_KEY] = (m.workspace_id, m.role) if m else (None, None)
        return None
    ws = default_workspace()
    if header and (ws is None or header not in (str(ws.id), ws.slug)):
        _deny(make_response(login_manager.unauthorized()))
    request.environ[_ENV_KEY] = (ws.id if ws else None, None)
    return None


def _cached():
    if not has_request_context():
        return None
    if _ENV_KEY not in request.environ:
        resolve_request_workspace()
    return request.environ.get(_ENV_KEY)


def resolved_workspace_id():
    """Current workspace id if this request already resolved one (never queries)."""
    if not has_request_context():
        return None
    return (request.environ.get(_ENV_KEY) or (None, None))[0]


def current_workspace_id() -> int | None:
    c = _cached()
    return c[0] if c else None


def current_workspace() -> Workspace | None:
    ws_id = current_workspace_id()
    return db.session.get(Workspace, ws_id) if ws_id is not None else None


def current_role() -> str | None:
    c = _cached()
    return c[1] if c else None


def workspace_refused() -> bool:
    """True once this request's X-Workspace (or token workspace) has been refused."""
    return has_request_context() and bool(request.environ.get(_DENIED_KEY))


def safe_current_workspace_id() -> int | None:
    """current_workspace_id() for page chrome (nav, error pages): None once the request's
    workspace was refused, instead of raising the same 403 again. Before any refusal it
    resolves normally, so it never lets a request past the check. Views and role checks keep
    using current_workspace_id()."""
    return None if workspace_refused() else current_workspace_id()


def safe_current_role() -> str | None:
    return None if workspace_refused() else current_role()


def safe_current_workspace() -> Workspace | None:
    return None if workspace_refused() else current_workspace()


def token_role(tok) -> str | None:
    """Role a scoped token acts with in its workspace (before scopes are applied)."""
    if tok.service_account_id:
        sa = tok.service_account
        return sa.role_ceiling if sa.workspace_id == tok.workspace_id and sa.role_ceiling in RANK else None
    m = membership(tok.user, tok.workspace_id)
    return m.role if m else None


def role_of(user, workspace=None) -> str | None:
    """User's role in `workspace` (default: the current workspace when `user` is the signed-in
    user of this request, else the user's first workspace). A service account's role is its
    ceiling, in its own workspace only."""
    if _is_bot(user):
        ws_id = getattr(workspace, "id", workspace)
        if ws_id is not None and ws_id != user.workspace_id:
            return None
        return user.role_ceiling if user.role_ceiling in RANK else None
    if workspace is not None:
        m = membership(user, workspace)
        return m.role if m else None
    if has_request_context():
        from flask_login import current_user
        if current_user.is_authenticated and not _is_bot(current_user) \
                and getattr(user, "id", None) == current_user.id:
            return current_role()
    mems = memberships_of(user)
    return mems[0].role if mems else None


# --- query helpers ----------------------------------------------------------------------
def scoped_select(model):
    """select(model) limited to the current workspace (matches nothing without one)."""
    ws_id = current_workspace_id()
    stmt = db.select(model)
    return stmt.where(model.workspace_id == ws_id) if ws_id is not None else stmt.where(false())


def get_scoped_or_404(model, item_id, description=None):
    """Row by primary key, or 404 if missing or owned by another workspace (no existence leak)."""
    obj = db.session.get(model, item_id)
    if obj is None or obj.workspace_id != current_workspace_id() or current_workspace_id() is None:
        abort(404, description=description or f"{model.__name__} {item_id} not found")
    return obj



def _model_for_table(table):
    """Mapped class for a Table (or table name), or None."""
    name = getattr(table, "name", table)
    for mapper in db.Model.registry.mappers:
        if mapper.local_table is not None and mapper.local_table.name == name:
            return mapper.class_
    return None


def _workspace_parent_refs(model):
    """(fk_column_name, parent_model) for FKs from `model` to another workspace-scoped table.

    Skips workspace_id itself and FKs to non-tenant tables (users, series, ...). Used by the
    before_flush guard so admin forms cannot link a child (task, plan entry, generated :ref)
    to a parent in another workspace.
    """
    from platform_app.core.models.workspace import WorkspaceScoped
    refs = []
    table = getattr(model, "__table__", None)
    if table is None:
        return refs
    for col in table.columns:
        if col.name == "workspace_id":
            continue
        for fk in col.foreign_keys:
            if fk.column.table.name == "workspaces":
                continue
            parent = _model_for_table(fk.column.table)
            if parent is None or not issubclass(parent, WorkspaceScoped):
                continue
            refs.append((col.name, parent))
    return refs


def _resolve_parent(session, obj, fk_attr, parent_model):
    """Parent row for obj.fk_attr: identity map, pending new rows, or the relationship."""
    parent_id = getattr(obj, fk_attr, None)
    if parent_id is not None:
        parent = session.get(parent_model, parent_id)
        if parent is not None:
            return parent
        for pending in session.new:
            if isinstance(pending, parent_model) and getattr(pending, "id", None) == parent_id:
                return pending
    rel = fk_attr[:-3] if fk_attr.endswith("_id") else None
    if rel and hasattr(obj, rel):
        return getattr(obj, rel)
    return None


def _check_ref_workspaces(session, flush_context, instances):
    """before_flush: a workspace-scoped child and its workspace-scoped parent must match.

    Catches cross-workspace links from admin forms (and any other path that bypasses the
    API's _check_refs). Raises ValueError so the flush fails closed.
    """
    from platform_app.core.models.workspace import WorkspaceScoped
    for obj in list(session.new) + [o for o in session.dirty if session.is_modified(o)]:
        if not isinstance(obj, WorkspaceScoped):
            continue
        child_ws = obj.workspace_id
        if child_ws is None and obj.workspace is not None:
            child_ws = obj.workspace.id
        if child_ws is None:
            continue  # _fill_workspace_ids runs in the same flush; missing id is handled there
        for fk_attr, parent_model in _workspace_parent_refs(type(obj)):
            if getattr(obj, fk_attr, None) is None and not (
                    fk_attr.endswith("_id") and getattr(obj, fk_attr[:-3], None) is not None):
                continue
            parent = _resolve_parent(session, obj, fk_attr, parent_model)
            if parent is None:
                continue  # missing parent: the DB foreign key rejects it
            parent_ws = parent.workspace_id
            if parent_ws is None and parent.workspace is not None:
                parent_ws = parent.workspace.id
            if parent_ws is not None and parent_ws != child_ws:
                raise ValueError(
                    f"{type(obj).__name__}.{fk_attr} points at {parent_model.__name__} "
                    f"in workspace {parent_ws}, but this row is in workspace {child_ws}"
                )


def _fill_workspace_ids(session, flush_context, instances):
    """before_flush: new WorkspaceScoped rows created during a request without an explicit
    workspace_id get the request's current workspace. If the request has none (a signed-in user
    without memberships) the flush fails with NoWorkspaceError (403) instead of quietly using
    the default workspace. Outside requests the column default picks the default workspace."""
    if not has_request_context():
        return
    from platform_app.core.models.workspace import NoWorkspaceError, WorkspaceScoped
    for obj in list(session.new):
        if isinstance(obj, WorkspaceScoped) and obj.workspace_id is None and obj.workspace is None:
            ws_id = current_workspace_id()
            if ws_id is None:
                raise NoWorkspaceError()
            obj.workspace_id = ws_id


_listening = False


def init_workspaces(app):
    global _listening
    if not _listening:
        from sqlalchemy import event
        from sqlalchemy.orm import Session
        event.listen(Session, "before_flush", _fill_workspace_ids)
        event.listen(Session, "before_flush", _check_ref_workspaces)
        _listening = True

    def user_workspaces():
        from flask_login import current_user
        return memberships_of(current_user) if current_user.is_authenticated else []

    from platform_app.core.invites import signup_open
    def role_at_least_tpl(minimum: str) -> bool:
        return role_at_least(safe_current_role(), minimum)

    # Templates get the safe lookups: a page (or the 403 page itself) rendered after the request's
    # workspace was refused shows no workspace instead of raising the 403 again (P3.4).
    app.jinja_env.globals.update(current_workspace=safe_current_workspace, current_role=safe_current_role,
                                 user_workspaces=user_workspaces, signup_open=signup_open,
                                 role_at_least=role_at_least_tpl)
