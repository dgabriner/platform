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


def _edit(path, *statements):
    """Change a built snapshot with Land's CHECK rules off (to plant values the contract forbids)."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA ignore_check_constraints = ON")
    for sql, *args in statements:
        conn.execute(sql, *args)
    conn.commit()
    conn.close()
    return path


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
    assert "data-land-top" in home and 'data-land-group="ranked"' in home
    assert 'data-land-group="below_county_bar"' in home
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
    top = quiet.split("data-land-top", 1)[1].split("data-land-workbench", 1)[0]
    assert top.index("ex-ridge") < top.index("ex-creek") and "ex-oak" not in top  # top list is ranked only
    assert 'data-land-group="excluded"' in quiet and "Excluded: drive over max, 95 min, measured" in quiet
    # rows sort inside their group; groups keep the contract's order (ranked first)
    assert order(client.get("/land/?sort=price&dir=desc").data.decode()) == ["ex-oak", "ex-creek", "ex-ridge"]
    assert order(client.get("/land/?sort=price").data.decode()) == ["ex-creek", "ex-oak", "ex-ridge"]
    assert order(client.get("/land/?max_drive=150").data.decode()) == ["ex-oak", "ex-creek"]
    assert order(client.get("/land/?county=Sample").data.decode()) == ["ex-creek"]
    assert order(client.get("/land/?group=below_county_bar").data.decode()) == ["ex-ridge"]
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


@pytest.mark.parametrize("version", [2, 0])
def test_unknown_schema_version_is_refused(app, client, login, owner, tmp_path, caplog, version):
    app.config["LAND_SNAPSHOT_PATH"] = make_snapshot.build(tmp_path / "v.sqlite", schema_version=version)
    login(owner)
    r = client.get("/land/")
    assert r.status_code == 503 and "Snapshot not supported" in r.data.decode()
    assert "Example Oak Flat" not in r.data.decode()
    assert "land snapshot not supported" in caplog.text
    assert not _home_has_card(client)


def test_missing_meta_row_is_refused(app, client, login, owner, tmp_path):
    path = make_snapshot.build(tmp_path / "m.sqlite")
    app.config["LAND_SNAPSHOT_PATH"] = _edit(path, ("DELETE FROM meta",))
    login(owner)
    assert client.get("/land/").status_code == 503


def test_garbage_file_is_refused(app, client, login, owner, tmp_path):
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a sqlite file at all" * 100)
    app.config["LAND_SNAPSHOT_PATH"] = str(bad)
    login(owner)
    assert client.get("/land/").status_code == 503


def test_javascript_link_is_not_rendered_as_link(client, login, owner, snap_path):
    _edit(snap_path, ("INSERT INTO listing_links VALUES ('ex-creek', 0, 'Bad link', 'javascript:alert(1)')",),
          ("UPDATE dossier_items SET source_url = 'javascript:alert(2)' WHERE parcel_key = 'ex-creek' "
           "AND section = 'research' AND position = 0",))
    login(owner)
    for url in ("/land/", "/land/ex-creek", "/land/compare?ids=ex-creek"):
        html = client.get(url).data.decode()
        assert 'href="javascript:' not in html.lower(), url
        assert "javascript:alert(1)" in html  # shown as text
    assert "javascript:alert(2)" in client.get("/land/ex-creek").data.decode()  # dossier source as text
    html = client.get("/land/ex-oak").data.decode()
    assert '<a href="https://listings.example.test/oak" rel="noopener noreferrer" target="_blank"' in html
    assert '<a href="https://county.example.test/planning" rel="noopener noreferrer"' in html
    assert safe_link("JavaScript:alert(1)") is None and safe_link("data:text/html,x") is None
    assert safe_link("//evil.example.test") is None and safe_link("https://ok.example.test/a") == "https://ok.example.test/a"


def test_html_in_dossier_text_is_escaped(client, login, owner, snap_path):
    _edit(snap_path, ("UPDATE dossier_items SET text = ? WHERE parcel_key = 'ex-creek' AND section = 'concerns'",
                      ("<script>alert('x')</script><b>bold claim</b> (fake)",)),
          ("UPDATE dossier_items SET source_label = '<i>not markup</i>' WHERE parcel_key = 'ex-creek'"
           " AND section = 'research' AND position = 0",),
          ("UPDATE properties SET display_address = '<u>Creek</u> (fake)' WHERE parcel_key = 'ex-creek'",))
    login(owner)
    html = client.get("/land/ex-creek").data.decode()
    assert "<script>alert(" not in html and "<b>bold claim</b>" not in html and "<u>Creek" not in html
    assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;&lt;b&gt;bold claim&lt;/b&gt;" in html
    assert "<i>not markup</i>" not in html and "&lt;i&gt;not markup&lt;/i&gt;" in html
    assert "&lt;u&gt;Creek&lt;/u&gt;" in html
    sections = re.findall(r'data-land-section="([a-z]+)"', html)
    assert sections == ["snapshot", "why", "concerns", "research", "attribution"]  # the contract's order


def test_file_is_opened_read_only(app, snap_path):
    before = Path(snap_path).read_bytes()
    conn = connect(snap_path)
    try:
        for sql in ("INSERT INTO properties (parcel_key, display_address) VALUES ('x', 'y')", "CREATE TABLE land_x (a)",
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
                                   meta_overrides={"source_sha": "fedcba9876543210fedcba9876543210fedcba98"})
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


def test_schema_is_lands_verbatim_and_the_app_uses_the_same_bytes():
    from platform_app.apps.land import contract
    ours = (FIXTURES / "schema-v1.json").read_bytes()
    assert contract.SCHEMA_FILE.read_bytes() == ours
    schema = json.loads(ours)
    assert schema["title"] == "Platform snapshot v1"
    assert set(schema["required"]) == set(contract.TABLE_COLUMNS)
    for table, cols in contract.TABLE_COLUMNS.items():
        node = schema["properties"][table]
        item = node if table == "meta" else node["items"]
        assert set(item["properties"]) == set(cols), table
    assert tuple(schema["properties"]["dossier_items"]["items"]["properties"]["section"]["enum"]) == contract.SECTIONS
    assert tuple(schema["properties"]["property_profiles"]["items"]["properties"]["group_key"]["enum"]) == \
        contract.GROUP_KEYS


def test_generated_fixture_conforms_to_the_contract(tmp_path):
    from platform_app.apps.land import contract
    path = make_snapshot.build(tmp_path / "s.sqlite")
    conn = sqlite3.connect(path)
    try:
        assert contract.contract_errors(conn, key_ok=lambda k: True) == []
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        kinds = {r[0] for r in conn.execute("SELECT type FROM sqlite_master")}
        assert kinds == {"table", "index"}
        cols = {t: tuple(r[1] for r in conn.execute(f"PRAGMA table_info({t})")) for t in contract.TABLE_COLUMNS}
        assert {t: set(c) for t, c in cols.items()} == {t: set(c) for t, c in contract.TABLE_COLUMNS.items()}
        meta = contract.read_meta(conn)
        assert meta["schema_version"] == 1 and meta["source_sha"].startswith("0123456")
        assert "cli_sha" not in cols["meta"]
        for layer in conn.execute("SELECT geojson FROM map_layers"):
            for f in json.loads(layer[0])["features"]:
                assert f["geometry"]["type"] == "Point"
                assert all(round(c, 4) == c for c in f["geometry"]["coordinates"])
    finally:
        conn.close()


@pytest.mark.parametrize("sql,fragment", [
    ("UPDATE properties SET lat = 38.51234, bbox_south = 38.51234, bbox_north = 38.51234 WHERE parcel_key = 'ex-oak'",
     "rounded to 4"),
    ("UPDATE properties SET bbox_west = -122.0 WHERE parcel_key = 'ex-oak'", "bbox is not the point"),
    ("UPDATE dossier_items SET text = '<b>x</b>' WHERE rowid = 1", "has HTML"),
    ("UPDATE dossier_items SET section = 'gossip' WHERE rowid = 1", "not an allowed value"),
    ("UPDATE listing_links SET url = 'ftp://x.example.test/a' WHERE rowid = 1", "does not match the pattern"),
    ("UPDATE listing_links SET url = 'https://x.example.test/a' || char(10) WHERE rowid = 1",
     "does not match the pattern"),
    ("UPDATE meta SET generated_at = '2026-10-20T16:41:00Z'", "$.meta.generated_at"),
    ("UPDATE meta SET row_counts = '{}'", "is required"),
    ("UPDATE properties SET price = 1.5 WHERE rowid = 1", "wrong type"),
    ("UPDATE property_profiles SET score = 101 WHERE rowid = 1", "above the maximum"),
    ("UPDATE map_layers SET geojson = replace(geojson, '\"Point\"', '\"Polygon\"')", "must be 'Point'"),
    ("UPDATE map_layers SET geojson = replace(geojson, '\"visible\":true', '\"visible\":1')", "wrong type"),
    ("UPDATE map_layers SET geojson = '{not json'", "is not JSON"),
    ("DELETE FROM listing_links WHERE rowid = 1", "row_counts.listing_links"),
])
def test_contract_check_catches_breaks(tmp_path, sql, fragment):
    from platform_app.apps.land import contract
    path = _edit(make_snapshot.build(tmp_path / "b.sqlite"), (sql,))
    conn = sqlite3.connect(path)
    try:
        errors = contract.contract_errors(conn)
    finally:
        conn.close()
    assert any(fragment in e for e in errors), errors


def test_lands_own_fixture_when_given(app, client, login, owner, tmp_path):
    """Runs only when LAND_CONTRACT_FIXTURE points at Land's tests/fixtures/platform-snapshot-v1.sqlite
    (not committed here: the binary size gate). Checks it against the contract, then opens every page
    on it for every profile."""
    import hashlib
    import shutil

    from platform_app.apps.land import contract
    from platform_app.apps.land.snapshot import key_is_routable
    src = os.environ.get("LAND_CONTRACT_FIXTURE")
    if not src:
        pytest.skip("set LAND_CONTRACT_FIXTURE to Land's platform-snapshot-v1.sqlite to run")
    path = tmp_path / "land-fixture.sqlite"
    shutil.copyfile(src, path)
    print("LAND_CONTRACT_FIXTURE sha256", hashlib.sha256(path.read_bytes()).hexdigest())
    conn = connect(str(path))
    try:
        assert contract.contract_errors(conn, key_ok=key_is_routable) == []
        profiles = [r[0] for r in conn.execute("SELECT id FROM profiles")]
        keys = {(r[0], r[1]) for r in conn.execute("SELECT profile_id, parcel_key FROM property_profiles")}
        sets = {(r[0], r[1]) for r in conn.execute("SELECT profile_id, set_id FROM comparison_sets")}
        sha = conn.execute("SELECT source_sha FROM meta").fetchone()[0]
        first = json.loads(conn.execute("SELECT profile_ids FROM meta").fetchone()[0])[0]
    finally:
        conn.close()
    app.config["LAND_SNAPSHOT_PATH"] = str(path)
    login(owner)
    if len(profiles) > 1:  # the default view (no ?profile=) picks meta.profile_ids[0]
        assert f'<option value="{first}" selected>' in client.get("/land/").data.decode()
    print("LAND_CONTRACT_FIXTURE default profile", first)
    from flask import url_for
    with client.application.test_request_context():
        urls = [url_for("land.home", profile=p) for p in profiles]
        urls += [url_for("land.map_view", profile=p) for p in profiles]
        urls += [url_for("land.compare", profile=p, set=s) for p, s in sets]
        urls += [url_for("land.detail", property_id=k, profile=p) for p, k in keys]
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, url
        html = r.data.decode()
        assert f"CLI {sha[:7]}" in html and "<script>alert" not in html
    assert any("data-land-best" in client.get(u).data.decode() for u in urls if "set=" in u)


def test_comparison_set_page(client, login, owner, snap_path):
    login(owner)
    html = client.get("/land/compare").data.decode()
    assert "data-land-sets" in html and "Oak versus Creek (fake)" in html
    html = client.get("/land/compare?set=oak-vs-creek").data.decode()
    assert 'data-land-set="oak-vs-creek"' in html and "Drive from Example City" in html
    assert html.count("data-land-best") == 2 and "<b>1h 35m</b>" in html
    assert 'href="/land/ex-oak' in html and 'href="/land/ex-creek' in html
    assert "not in the snapshot" in client.get("/land/compare?set=nope").data.decode()


ODD_KEYS = {"ex-oak": "property:42", "ex-creek": "a key with space", "ex-ridge": "apn/123-456"}


@pytest.fixture()
def odd_snap(app, tmp_path):
    """The fake snapshot with opaque keys that hold ':', a space and '/'."""
    path = make_snapshot.build(tmp_path / "odd.sqlite")
    conn = sqlite3.connect(path)
    for table in ("properties", "property_profiles", "listing_links", "dossier_items", "comparison_members"):
        for old, new in ODD_KEYS.items():
            conn.execute(f"UPDATE {table} SET parcel_key = ? WHERE parcel_key = ?", (new, old))
    for old, new in ODD_KEYS.items():
        conn.execute("UPDATE map_layers SET geojson = replace(geojson, ?, ?)",
                     (f'"parcel_key":{json.dumps(old)}', f'"parcel_key":{json.dumps(new)}'))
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
    for url in urls.values():
        assert f'href="{url}' in client.get("/land/map").data.decode()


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
    for key in ("/lead", "a//b", "map", "compare", "x/../y", "./x", "x/.", "", "k" * 121, None, 42):
        assert not key_is_routable(key), key
    for key in ("property:42", "a key with space", "apn/123-456", "trail/", "q?x#y", "..x", "a.b/c"):
        assert key_is_routable(key), key


# --- land-view-lows ----------------------------------------------------------------------------
def test_map_text_names_the_setting_in_use(app, client, login, owner, snap_path):
    login(owner)
    app.config.update(MAP_STYLE_URL="https://global.example.test/style.json",
                      LAND_MAP_STYLE_URL="https://land-tiles.example.test/style.json")
    assert "Map style from LAND_MAP_STYLE_URL." in client.get("/land/map").data.decode()
    app.config["LAND_MAP_STYLE_URL"] = None
    assert "Map style from MAP_STYLE_URL." in client.get("/land/map").data.decode()
    app.config["MAP_STYLE_URL"] = None
    html = client.get("/land/map").data.decode()
    assert "Map off: set LAND_MAP_STYLE_URL (or MAP_STYLE_URL) to a style JSON URL" in html


def test_other_apps_map_text_still_names_map_style_url(app):
    with app.test_request_context():
        from flask import render_template_string
        tpl = '{% from "macros/maps.html" import property_map %}{{ property_map([], None) }}'
        assert "set MAP_STYLE_URL to a style JSON URL" in render_template_string(tpl)


@pytest.mark.parametrize("profile_ids", [
    '["danny-default", ["nested"], {"x": 1}, 7, null, "quiet-retreat"]',
    '[["only"], {"bad": true}]',
])
def test_non_text_profile_ids_are_skipped_not_500(client, login, owner, snap_path, profile_ids):
    _edit(snap_path, ("UPDATE meta SET profile_ids = ?", (profile_ids,)))
    login(owner)
    for url in ("/land/", "/land/map", "/land/compare?ids=ex-oak"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
    assert '<option value="danny-default" selected>' in client.get("/land/").data.decode()


def test_compare_cuts_to_max_ids_before_any_lookup(app, client, login, owner, snap_path, monkeypatch):
    from platform_app.apps.land import snapshot
    from platform_app.apps.land.snapshot import MAX_COMPARE
    lookups = []
    real_row = snapshot.Snapshot.row

    def counting_row(self, key, profile):
        lookups.append(key)
        return real_row(self, key, profile)
    monkeypatch.setattr(snapshot.Snapshot, "row", counting_row)
    login(owner)
    many = "&".join(f"ids=k{i}" for i in range(500))
    r = client.get(f"/land/compare?{many}")
    assert r.status_code == 200
    assert len(lookups) <= 2 * MAX_COMPARE  # the whole-key probe and the compare, each at most MAX_COMPARE
    assert set(lookups) <= {f"k{i}" for i in range(MAX_COMPARE)}
    lookups.clear()
    r = client.get("/land/compare?ids=" + ",".join(f"k{i}" for i in range(500)))
    assert r.status_code == 200 and len(lookups) <= 1 + MAX_COMPARE
    lookups.clear()
    assert client.get("/land/compare?ids=ex-oak,ex-creek").status_code == 200
    assert "Example Creek Bend (fake)" in client.get("/land/compare?ids=ex-oak,ex-creek").data.decode()


def test_home_opens_the_snapshot_once(app, client, login, owner, snap_path, monkeypatch):
    from platform_app.apps.land import snapshot
    opens = []
    real_open = snapshot.open_snapshot

    def counting_open():
        opens.append(1)
        return real_open()
    monkeypatch.setattr(snapshot, "open_snapshot", counting_open)
    login(owner)
    assert 'data-home-card="land"' in client.get("/home").data.decode()
    assert len(opens) == 1
    opens.clear()
    assert 'data-home-card="land"' in client.get("/home").data.decode()  # no cache across requests
    assert len(opens) == 1


@pytest.mark.parametrize("order,default", [
    (None, "danny-default"),                                  # Land's order: danny-default first
    (["quiet-retreat", "danny-default"], "quiet-retreat"),    # not id order: profile_ids[0] wins
])
def test_default_view_uses_first_profile_id(app, client, login, owner, tmp_path, order, default):
    path = make_snapshot.build(tmp_path / "order.sqlite", profile_order=order)
    app.config["LAND_SNAPSHOT_PATH"] = path
    conn = sqlite3.connect(path)
    first = json.loads(conn.execute("SELECT profile_ids FROM meta").fetchone()[0])[0]
    conn.close()
    assert first == default
    login(owner)
    for url in ("/land/", "/land/map"):  # compare has no picker
        assert f'<option value="{default}" selected>' in client.get(url).data.decode(), url
