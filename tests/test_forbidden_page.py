"""P3.4: a page request whose X-Workspace names a workspace the user may not use gets a real
403 page, not a 500 from the error page resolving the same workspace again. The API answers stay
as they were, and the normal lookups still raise 403 (nothing else swallows it)."""
import pytest
from werkzeug.exceptions import Forbidden

PAGES = ["/commodities/", "/", "/dashboard"]


@pytest.fixture()
def real_errors(app):
    """Turn exception propagation off so an error inside the error handler shows up as the
    500 a user would see, instead of a test exception."""
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return app


def _assert_403_page(r, needle):
    body = r.get_data(as_text=True)
    assert r.status_code == 403, (r.status_code, body[:300])
    assert r.mimetype == "text/html"
    assert "403" in body and "Forbidden" in body and "Back home" in body
    assert needle in body
    assert "Sign out" in body  # the nav still renders for the signed-in user


@pytest.mark.parametrize("path", PAGES)
def test_foreign_workspace_header_gets_403_page(real_errors, client, login, member, make_workspace, path):
    make_workspace("private")
    login(member)
    r = client.get(path, headers={"X-Workspace": "private"})
    _assert_403_page(r, "You are not a member of workspace &#39;private&#39;.")


@pytest.mark.parametrize("path", PAGES)
def test_unknown_workspace_id_gets_403_page(real_errors, client, login, member, path):
    login(member)
    r = client.get(path, headers={"X-Workspace": "999999"})
    _assert_403_page(r, "You are not a member of workspace &#39;999999&#39;.")


def test_own_workspace_header_still_works(real_errors, client, login, member):
    from platform_app.core.workspaces import ensure_default_workspace
    login(member)
    ws = ensure_default_workspace()
    for key in (str(ws.id), ws.slug):
        r = client.get("/commodities/", headers={"X-Workspace": key})
        assert r.status_code == 200 and ws.name in r.get_data(as_text=True)


def test_api_answers_unchanged(real_errors, client, login, member, make_workspace, scoped_token):
    make_workspace("private")
    r = client.get("/api/v1/commodities", headers=scoped_token(["commodities:read"]) | {"X-Workspace": "private"})
    assert r.status_code == 403 and r.json["code"] == 403
    assert r.json["message"] == "This token is pinned to another workspace."
    login(member)
    r = client.get("/api/v1/commodities", headers={"X-Workspace": "private"})
    assert r.status_code == 403 and r.mimetype == "application/json"
    assert r.json == {"code": 403, "status": "Forbidden",
                      "message": "You are not a member of workspace 'private'."}


def test_anonymous_foreign_header_still_asks_to_sign_in(real_errors, client, make_workspace):
    make_workspace("private")
    r = client.get("/commodities/", headers={"X-Workspace": "private"})
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_normal_lookups_still_raise_after_a_denial(app, member, make_workspace):
    """Only the safe lookups (templates, nav) return None after a refusal; the ones used by
    views and role checks keep raising 403 every time."""
    from flask_login import login_user

    from platform_app.core import workspaces as w
    make_workspace("private")
    with app.test_request_context("/commodities/", headers={"X-Workspace": "private"}):
        login_user(member)
        with pytest.raises(Forbidden):
            w.current_workspace_id()
        for fn in (w.current_workspace_id, w.current_role, w.current_workspace):
            with pytest.raises(Forbidden):
                fn()
        assert w.safe_current_workspace_id() is None
        assert w.safe_current_role() is None
        assert w.safe_current_workspace() is None


def test_safe_lookup_raises_when_nothing_was_refused_yet(app, member, make_workspace):
    """The safe lookup is not a way around the check: before any refusal it resolves normally,
    so the first lookup in a request still raises 403."""
    from flask_login import login_user

    from platform_app.core import workspaces as w
    make_workspace("private")
    with app.test_request_context("/", headers={"X-Workspace": "private"}):
        login_user(member)
        with pytest.raises(Forbidden):
            w.safe_current_workspace_id()
        assert w.safe_current_workspace_id() is None


def test_safe_lookup_matches_normal_lookup_when_allowed(app, member):
    from flask_login import login_user

    from platform_app.core import workspaces as w
    with app.test_request_context("/"):
        login_user(member)
        assert w.safe_current_workspace_id() == w.current_workspace_id() is not None
        assert w.safe_current_role() == w.current_role() == "member"
        assert w.safe_current_workspace().id == w.current_workspace().id
