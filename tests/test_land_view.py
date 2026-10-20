"""Land Intelligence read only app (land-view): access, snapshot handling, escaping, map style."""
import importlib.util
import json
import os
import re
import sqlite3
from pathlib import Path

import pytest

from platform_app.apps.land.snapshot import connect, format_pt, safe_link

FIXTURES = Path(__file__).parent / "fixtures" / "land"
_spec = importlib.util.spec_from_file_location("land_make_snapshot", FIXTURES / "make_snapshot.py")
make_snapshot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_snapshot)

PAGES = ("/land/", "/land/ex-oak", "/land/map", "/land/compare?ids=ex-oak,ex-creek")


@pytest.fixture(autouse=True)
def land_workspace(app):
    """Pin land to the default workspace (LAND_WORKSPACE_ID); tests that need it unset clear it."""
    from platform_app.core.workspaces import ensure_default_workspace
    app.config["LAND_WORKSPACE_ID"] = ensure_default_workspace().id
    return app.config["LAND_WORKSPACE_ID"]


@pytest.fixture()
def snap_path(app, tmp_path):
    path = make_snapshot.build(tmp_path / "current.sqlite")
    app.config["LAND_SNAPSHOT_PATH"] = path
    return path


def _home_has_card(client):
    return 'data-home-card="land"' in client.get("/home").data.decode()


def test_anonymous_redirects_to_login(client, snap_path):
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"], url


@pytest.mark.parametrize("who", ["viewer", "member", "admin_user"])
def test_other_roles_get_403_by_default(client, login, snap_path, request, who):
    login(request.getfixturevalue(who))
    for url in PAGES:
        assert client.get(url).status_code == 403, url
    assert not _home_has_card(client)


def test_admin_allowed_when_listed(app, client, login, admin_user, snap_path):
    app.config["LAND_ALLOWED_ROLES"] = "owner, admin"
    login(admin_user)
    assert client.get("/land/").status_code == 200
    assert _home_has_card(client)


def test_owner_sees_all_four_pages(client, login, owner, snap_path):
    login(owner)
    for url in PAGES:
        r = client.get(url)
        assert r.status_code == 200, url
        html = r.data.decode()
        assert '<meta name="robots" content="noindex, nofollow">' in html
        assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
        assert "Data as of 2026-10-20 9:41 AM PT, CLI 0123456" in html
    home = client.get("/land/").data.decode()
    assert "data-land-top" in home and 'data-land-group="Shortlist"' in home
    assert "Example Oak Flat (fake)" in home
    assert "Fake dossier for Example Oak Flat (fake)" in client.get("/land/ex-oak").data.decode()
    compare = client.get("/land/compare?ids=ex-oak,ex-creek").data.decode()
    assert compare.count('href="/land/ex-') >= 2 and "Example Creek Bend (fake)" in compare
    assert _home_has_card(client)


def test_bearer_token_gets_nothing(client, owner, token_for, snap_path):
    hd = token_for(owner)
    for url in PAGES:
        assert client.get(url, headers=hd).status_code in (401, 403), url
    assert not any(r.rule.startswith("/api/v1/land") for r in client.application.url_map.iter_rules())


def test_profile_choice_sort_and_filter(client, login, owner, snap_path):
    login(owner)
    def order(html):
        table = html.split("data-land-workbench", 1)[1]
        return re.findall(r'data-property-id="([a-z-]+)"', table)
    quiet = client.get("/land/?profile=quiet-retreat").data.decode()
    assert quiet.split("data-land-top", 1)[1].index("ex-ridge") < quiet.split("data-land-top", 1)[1].index("ex-oak")
    assert order(client.get("/land/?sort=price&dir=desc").data.decode()) == ["ex-oak", "ex-creek", "ex-ridge"]
    assert order(client.get("/land/?sort=price").data.decode()) == ["ex-ridge", "ex-creek", "ex-oak"]
    assert order(client.get("/land/?max_drive=150").data.decode()) == ["ex-oak", "ex-creek"]
    assert order(client.get("/land/?county=Sample+County").data.decode()) == ["ex-creek"]
    assert order(client.get("/land/?group=Maybe+later").data.decode()) == ["ex-ridge"]
    # unknown sort or junk numbers fall back instead of failing
    assert client.get("/land/?sort=drop+table&min_score=nan&max_drive=abc").status_code == 200
    assert client.get("/land/nope").status_code == 404


def test_no_snapshot_shows_empty_state_and_hides_card(app, client, login, owner, tmp_path):
    app.config["LAND_SNAPSHOT_PATH"] = str(tmp_path / "missing.sqlite")
    login(owner)
    r = client.get("/land/")
    assert r.status_code == 200 and "No snapshot yet" in r.data.decode()
    assert not _home_has_card(client)
    app.config["LAND_SNAPSHOT_PATH"] = ""
    assert "No snapshot yet" in client.get("/land/map").data.decode()
    assert not _home_has_card(client)


@pytest.mark.parametrize("version", ["2", "0", ""])
def test_unknown_schema_version_is_refused(app, client, login, owner, tmp_path, caplog, version):
    app.config["LAND_SNAPSHOT_PATH"] = make_snapshot.build(tmp_path / "v.sqlite", schema_version=version)
    login(owner)
    r = client.get("/land/")
    assert r.status_code == 503 and "Snapshot not supported" in r.data.decode()
    assert "Example Oak Flat" not in r.data.decode()
    assert "land snapshot not supported" in caplog.text
    assert not _home_has_card(client)


def test_garbage_file_is_refused(app, client, login, owner, tmp_path):
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a sqlite file at all" * 100)
    app.config["LAND_SNAPSHOT_PATH"] = str(bad)
    login(owner)
    assert client.get("/land/").status_code == 503


def test_javascript_link_is_not_rendered_as_link(client, login, owner, snap_path):
    login(owner)
    for url in ("/land/", "/land/ex-creek", "/land/compare?ids=ex-creek"):
        html = client.get(url).data.decode()
        assert 'href="javascript:' not in html.lower(), url
        assert "javascript:alert(1)" in html  # shown as text
    html = client.get("/land/ex-oak").data.decode()
    assert '<a href="https://listings.example.test/oak" rel="noopener noreferrer" target="_blank"' in html
    assert safe_link("JavaScript:alert(1)") is None and safe_link("data:text/html,x") is None
    assert safe_link("//evil.example.test") is None and safe_link("https://ok.example.test/a") == "https://ok.example.test/a"


def test_html_in_note_and_dossier_is_escaped(client, login, owner, snap_path):
    login(owner)
    html = client.get("/land/ex-creek").data.decode()
    assert "<script>alert(" not in html and "<b>bold claim</b>" not in html
    assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;&lt;b&gt;bold claim&lt;/b&gt;" in html
    assert "<i>not markup</i>" not in html and "&lt;i&gt;not markup&lt;/i&gt;" in html
    assert "<dt>facts</dt>" in html and "<dt>zoning</dt>" in html  # dossier as structured text


def test_file_is_opened_read_only(app, snap_path):
    before = Path(snap_path).read_bytes()
    conn = connect(snap_path)
    try:
        for sql in ("INSERT INTO notes (property_id, body) VALUES ('x', 'y')", "CREATE TABLE land_x (a)",
                    "DELETE FROM meta"):
            with pytest.raises(sqlite3.OperationalError):
                conn.execute(sql)
    finally:
        conn.close()
    assert Path(snap_path).read_bytes() == before


def test_map_uses_land_style_then_falls_back(app, client, login, owner, snap_path):
    app.config.update(MAP_STYLE_URL="https://global.example.test/style.json",
                      LAND_MAP_STYLE_URL="https://land-tiles.example.test/style.json")
    login(owner)
    html = client.get("/land/map").data.decode()
    assert 'data-style="https://land-tiles.example.test/style.json"' in html
    assert "vendor/maplibre-gl.js" in html and "data-maplibre" in html
    points = json.loads(re.search(r"data-points='([^']*)'", html).group(1).replace("&#34;", '"'))
    assert {p["name"] for p in points} == {"Example Oak Flat (fake)", "Example Creek Bend (fake)",
                                           "Example Ridge View (fake)"}
    assert all(set(p) == {"name", "lat", "lon"} for p in points)
    app.config["LAND_MAP_STYLE_URL"] = None
    assert 'data-style="https://global.example.test/style.json"' in client.get("/land/map").data.decode()
    app.config["MAP_STYLE_URL"] = None
    assert "data-maplibre" not in client.get("/land/map").data.decode()


def test_snapshot_swap_with_os_replace_between_requests(app, client, login, owner, snap_path, tmp_path):
    login(owner)
    assert "Example Oak Flat (fake)" in client.get("/land/").data.decode()
    incoming = make_snapshot.build(tmp_path / "incoming-1.sqlite", rename={"ex-oak": "Example Oak Swapped (fake)"},
                                   meta_overrides={"cli_sha": "fedcba9876543210fedcba9876543210fedcba98"})
    os.replace(incoming, snap_path)
    html = client.get("/land/").data.decode()
    assert "Example Oak Swapped (fake)" in html and "Example Oak Flat (fake)" not in html
    assert "CLI fedcba9" in html
    assert client.get("/land/ex-oak").status_code == 200


def test_allowed_roles_setting_is_checked_at_startup(monkeypatch):
    from platform_app.core.config import BaseConfig, parse_role_list
    assert parse_role_list("Owner, admin,owner", name="X") == ("owner", "admin")
    with pytest.raises(ValueError):
        parse_role_list("owner,boss", name="X")
    monkeypatch.setattr(BaseConfig, "LAND_ALLOWED_ROLES", "superuser")
    with pytest.raises(RuntimeError, match="LAND_ALLOWED_ROLES"):
        BaseConfig.validate()


def test_footer_time_is_pacific():
    assert format_pt("2026-01-15T20:05:00Z") == "2026-01-15 12:05 PM PT"
    assert format_pt("2026-07-01T07:00:00+00:00") == "2026-07-01 12:00 AM PT"
    assert format_pt("garbage") == "unknown"


def test_schema_file_matches_fixture_tables(tmp_path):
    schema = json.loads((FIXTURES / "schema-v1.json").read_text())
    conn = sqlite3.connect(make_snapshot.build(tmp_path / "s.sqlite"))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert tables == set(schema["required"]) == set(schema["properties"])
        for table in tables:
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            assert cols == list(schema["properties"][table]["items"]["properties"]), table
        meta = dict(conn.execute("SELECT key, value FROM meta"))
        assert set(schema["properties"]["meta"]["x-required-keys"]) <= set(meta)
    finally:
        conn.close()


ODD_KEYS = {"ex-oak": "property:42", "ex-creek": "a key with space", "ex-ridge": "apn/123-456"}


@pytest.fixture()
def odd_snap(app, tmp_path):
    """The fake snapshot with opaque keys that hold ':', a space and '/'."""
    path = make_snapshot.build(tmp_path / "odd.sqlite")
    conn = sqlite3.connect(path)
    for table in ("properties_view", "dossier_view", "map_points", "notes", "states", "research_tasks",
                  "listing_history"):
        for old, new in ODD_KEYS.items():
            conn.execute(f"UPDATE {table} SET property_id = ? WHERE property_id = ?", (new, old))
    conn.commit()
    conn.close()
    app.config["LAND_SNAPSHOT_PATH"] = path
    return path


def test_opaque_keys_route_to_the_dossier(client, login, owner, odd_snap):
    from flask import url_for
    login(owner)
    with client.application.test_request_context():
        urls = {key: url_for("land.detail", property_id=key) for key in ODD_KEYS.values()}
    assert urls["property:42"] in ("/land/property:42", "/land/property%3A42")
    assert urls["a key with space"] == "/land/a%20key%20with%20space"
    assert urls["apn/123-456"] == "/land/apn/123-456"
    for key, url in urls.items():
        r = client.get(url)
        assert r.status_code == 200, (key, url)
    home = client.get("/land/").data.decode()
    for url in urls.values():
        assert f'href="{url}' in home  # links built with url_for land on the dossier
    assert client.get("/land/map").status_code == 200 and client.get("/land/compare").status_code == 200


def test_compare_takes_opaque_keys(client, login, owner, odd_snap):
    login(owner)
    r = client.get("/land/compare", query_string=[("ids", "property:42"), ("ids", "a key with space"),
                                                  ("ids", "apn/123-456")])
    html = r.data.decode()
    assert r.status_code == 200
    for name in ("Example Oak Flat (fake)", "Example Creek Bend (fake)", "Example Ridge View (fake)"):
        assert name in html
    one = client.get("/land/compare", query_string={"ids": "property:42,apn/123-456"}).data.decode()
    assert "Example Oak Flat (fake)" in one and "Example Ridge View (fake)" in one


# --- LAND_WORKSPACE_ID -------------------------------------------------------------------------
def test_unset_workspace_id_means_unconfigured(app, client, login, owner, snap_path):
    app.config["LAND_WORKSPACE_ID"] = None
    login(owner)
    for url in PAGES:
        assert client.get(url).status_code == 404, url
    assert not _home_has_card(client)
    client.post("/logout")
    assert client.get("/land/").status_code == 404  # anonymous too: the app looks absent


def test_right_workspace_owner_gets_200(app, client, login, owner, snap_path, land_workspace):
    login(owner)
    assert client.get("/land/").status_code == 200 and _home_has_card(client)


def test_wrong_workspace_gets_403(app, client, login, make_user, make_workspace, snap_path, owner):
    other = make_workspace("other-ws")
    stranger = make_user("stranger@test.local", "owner", workspace=other)  # owner, but elsewhere
    login(stranger)
    for url in PAGES:
        assert client.get(url).status_code in (403, 404), url
    assert client.get("/land/").status_code == 403
    assert not _home_has_card(client)
    client.post("/logout")
    from platform_app.core.workspaces import set_membership
    from platform_app.core.extensions import db
    set_membership(owner, other, "owner")  # owner of both: only the land workspace opens it
    db.session.commit()
    login(owner)
    assert client.get("/land/", headers={"X-Workspace": "other-ws"}).status_code == 403
    assert client.get("/land/").status_code == 200


def test_pinning_to_another_workspace_locks_out_the_default_one(app, client, login, owner, snap_path,
                                                                make_workspace):
    app.config["LAND_WORKSPACE_ID"] = make_workspace("land-only").id
    login(owner)
    assert client.get("/land/").status_code == 403 and not _home_has_card(client)


# --- keys the route cannot reach (refused by the import) -----------------------------------------
def test_unreachable_keys_are_documented(client, login, owner, snap_path):
    from flask import url_for

    from platform_app.apps.land.snapshot import key_is_routable
    login(owner)
    with client.application.test_request_context():
        lead = url_for("land.detail", property_id="/lead")
    assert lead == "/land//lead" and client.get(lead).status_code == 308  # slashes merged: not the dossier
    assert "data-land-dossier" not in client.get("/land/map").data.decode()       # 'map' is the map page
    assert "data-land-compare-form" in client.get("/land/compare").data.decode()  # 'compare' is compare
    for key in ("/lead", "a//b", "map", "compare", "x/../y", "./x", "x/.", "", "k" * 513, None, 42):
        assert not key_is_routable(key), key
    for key in ("property:42", "a key with space", "apn/123-456", "trail/", "q?x#y", "..x", "a.b/c"):
        assert key_is_routable(key), key
