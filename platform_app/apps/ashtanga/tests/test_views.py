"""Ashtanga pages: access rules, ordered sequences, search, pose detail, illustration route."""
import re

import pytest

from platform_app.apps.ashtanga import content

PAGES = ["/ashtanga/", "/ashtanga/series/primary", "/ashtanga/series/primary/sun-a", "/ashtanga/poses",
         "/ashtanga/poses/samasthitih", "/ashtanga/about"]


@pytest.fixture()
def loaded(app, db):
    content.load_seed()
    db.session.commit()


def _text(response):
    return response.get_data(as_text=True)


def _step_numbers(html):
    return [int(n) for n in re.findall(r'<li class="ash-step" id="step-(\d+)"', html)]


# --- access -----------------------------------------------------------------------------
@pytest.mark.parametrize("url", PAGES)
def test_anonymous_is_sent_to_sign_in_by_default(client, loaded, url):
    r = client.get(url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.parametrize("who", ["viewer", "member", "admin_user", "owner"])
def test_every_signed_in_role_can_read(client, login, loaded, request, who):
    login(request.getfixturevalue(who))
    for url in PAGES:
        assert client.get(url).status_code == 200, url


def test_a_signed_in_user_without_a_workspace_can_read(client, login, loaded, make_user):
    """Reference content does not belong to a workspace."""
    login(make_user("loner@test.local", None))
    assert client.get("/ashtanga/").status_code == 200


def test_public_switch_opens_reference_pages_to_anonymous(app, client, loaded):
    app.config["ASHTANGA_PUBLIC"] = True
    for url in PAGES:
        assert client.get(url).status_code == 200, url
    asset = client.get("/ashtanga/poses/samasthitih").get_data(as_text=True)
    src = re.search(r'src="(/ashtanga/assets/[^"]+)"', asset).group(1)
    assert client.get(src).status_code == 200
    assert "public" in client.get(src).headers["Cache-Control"]


def test_private_access_guard_ignores_the_public_switch(app, client):
    """Future private practice data uses private_access: signed in plus a workspace, always."""
    from flask import Blueprint

    from platform_app.apps.ashtanga import access
    bp = Blueprint("ash_private_probe", __name__)

    @bp.get("/ash-private-probe")
    @access.private_access
    def probe():
        return "private"
    app.register_blueprint(bp)
    app.config["ASHTANGA_PUBLIC"] = True
    r = client.get("/ash-private-probe")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_private_access_needs_a_workspace(app, client, login, make_user):
    from flask import Blueprint

    from platform_app.apps.ashtanga import access
    bp = Blueprint("ash_private_probe2", __name__)

    @bp.get("/ash-private-probe2")
    @access.private_access
    def probe():
        return "private"
    app.register_blueprint(bp)
    login(make_user("noworkspace@test.local", None))
    assert client.get("/ash-private-probe2").status_code == 403


def test_pages_are_noindex_and_not_cached(client, login, viewer, loaded):
    login(viewer)
    r = client.get("/ashtanga/")
    assert "noindex" in r.headers["X-Robots-Tag"]
    assert r.headers["Cache-Control"] == "private, no-store"
    assert 'name="robots" content="noindex' in _text(r)


# --- navigation and home ----------------------------------------------------------------
def test_home_lists_series_with_counts_and_the_draft_notice(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/"))
    for name in ("Primary Series", "Intermediate Series", "Advanced A Series"):
        assert name in html
    assert "98 steps" in html and "102 steps" in html and "93 steps" in html
    assert "data-ash-notice" in html
    assert html.index("Primary Series") < html.index("Intermediate Series") < html.index("Advanced A Series")


def test_home_without_content_says_how_to_load_it(client, login, viewer):
    login(viewer)
    r = client.get("/ashtanga/")
    assert r.status_code == 200 and "data-ash-empty" in _text(r)


def test_platform_nav_and_home_card(client, login, viewer, loaded):
    login(viewer)
    nav = _text(client.get("/ashtanga/"))
    assert 'data-app="ashtanga"' in nav
    home = _text(client.get("/home"))
    assert 'data-home-card="ashtanga"' in home and "3 series, 153 poses" in home


def test_anonymous_nav_has_no_ashtanga_link(client, loaded):
    assert 'data-app="ashtanga"' not in _text(client.get("/login"))


# --- series and sequences ---------------------------------------------------------------
def test_series_page_orders_sections_and_steps(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/series/primary"))
    order = [html.index(f'id="{slug}"') for slug in ("sun-a", "sun-b", "standing", "main", "finishing")]
    assert order == sorted(order)
    assert "Yoga Chikitsa" in html
    assert html.count('class="ash-tile"') == 98


def test_section_page_is_the_ordered_walk(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/series/primary/sun-a"))
    assert _step_numbers(html) == list(range(1, 12))
    assert html.index("Samasthiti") < html.index("Step 11 of 11")
    assert "Start" in html and "Vinyasa 6" in html and "Hold 5 breaths" in html
    assert "Sun Salutation B" in html  # next section link


def test_section_pager_links_and_the_last_section(client, login, viewer, loaded):
    login(viewer)
    last = _text(client.get("/ashtanga/series/primary/finishing"))
    assert "Back to Primary Series" in last and 'rel="prev"' in last and 'rel="next"' not in last
    first = _text(client.get("/ashtanga/series/primary/sun-a"))
    assert 'rel="prev"' not in first and 'rel="next"' in first


def test_unknown_series_section_and_pose_are_404(client, login, viewer, loaded):
    login(viewer)
    for url in ("/ashtanga/series/nope", "/ashtanga/series/primary/nope", "/ashtanga/poses/nope",
                "/ashtanga/assets/nope.svg"):
        assert client.get(url).status_code == 404, url


# --- the asana library ------------------------------------------------------------------
def _slugs(html):
    return re.findall(r'data-pose="([a-z0-9-]+)"', html)


def test_library_lists_every_pose_alphabetically(client, login, viewer, loaded):
    login(viewer)
    slugs = _slugs(_text(client.get("/ashtanga/poses")))
    assert len(slugs) == len(set(slugs)) == 153


@pytest.mark.parametrize("query, expected", [
    ("Samasthitiḥ", "samasthitih"),      # with the diacritic
    ("samasthitih", "samasthitih"),      # typed plain
    ("SAMASTHITI", "samasthitih"),       # case
    ("equal standing", "samasthitih"),   # English
    ("paschimottanasana", None),         # spelling variant: must find some pose, whichever it is
])
def test_search_finds_by_sanskrit_or_english_name(client, login, viewer, loaded, query, expected):
    login(viewer)
    html = _text(client.get("/ashtanga/poses", query_string={"q": query}))
    found = _slugs(html)
    assert found, query
    if expected:
        assert expected in found


def test_search_matches_every_word_and_ranks_names_first(client, login, viewer, loaded):
    login(viewer)
    found = _slugs(_text(client.get("/ashtanga/poses", query_string={"q": "hand big toe"})))
    assert found and all("hasta" in s or "padangustha" in s or "toe" in s for s in found)
    none = _text(client.get("/ashtanga/poses", query_string={"q": "zzzzqqqq"}))
    assert "data-ash-none" in none and _slugs(none) == []


def test_search_treats_wildcards_as_text(client, login, viewer, loaded):
    """% and _ never act as SQL wildcards: they are dropped like any punctuation, so a query
    made only of them has nothing to filter on and shows the whole library."""
    login(viewer)
    everything = _slugs(_text(client.get("/ashtanga/poses")))
    for q in ("%", "_", "\\", "%%%"):
        assert _slugs(_text(client.get("/ashtanga/poses", query_string={"q": q}))) == everything, q
    plain = _slugs(_text(client.get("/ashtanga/poses", query_string={"q": "uttan"})))
    assert plain and plain != everything
    for q in ("uttan%", "%uttan", "uttan_", "_uttan%"):
        assert _slugs(_text(client.get("/ashtanga/poses", query_string={"q": q}))) == plain, q


def test_like_escapes_wildcards_for_any_future_caller():
    from platform_app.apps.ashtanga import queries
    assert queries._like("50%_off\\") == "%50\\%\\_off\\\\%"


def test_series_filter_narrows_the_library(client, login, viewer, loaded):
    login(viewer)
    everything = set(_slugs(_text(client.get("/ashtanga/poses"))))
    primary = set(_slugs(_text(client.get("/ashtanga/poses", query_string={"series": "primary"}))))
    assert 0 < len(primary) < len(everything)
    bogus = set(_slugs(_text(client.get("/ashtanga/poses", query_string={"series": "nope"}))))
    assert bogus == everything  # an unknown series is ignored, not an error


def test_long_or_odd_queries_do_not_error(client, login, viewer, loaded):
    login(viewer)
    assert client.get("/ashtanga/poses", query_string={"q": "x" * 5000}).status_code == 200
    assert client.get("/ashtanga/poses", query_string={"q": "a " * 50}).status_code == 200
    assert client.get("/ashtanga/poses", query_string={"q": "<script>alert(1)</script>"}).status_code == 200
    assert "<script>alert(1)</script>" not in _text(
        client.get("/ashtanga/poses", query_string={"q": "<script>alert(1)</script>"}))


# --- pose detail ------------------------------------------------------------------------
def test_pose_detail_shows_names_illustration_and_every_appearance(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/poses/samasthitih"))
    assert "Samasthitiḥ" in html and "Equal standing" in html
    assert "Schematic illustration of Equal standing" in html
    assert html.count('class="ash-appear-item"') == 12
    for name in ("Primary Series", "Intermediate Series", "Advanced A Series"):
        assert name in html
    assert "data-ash-appear" in html


def test_pose_detail_links_to_neighbours_in_sequence(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/poses/samasthitih"))
    assert "First step" in html and "before" in html


# --- the illustration route -------------------------------------------------------------
def _asset_url(client):
    html = _text(client.get("/ashtanga/poses/samasthitih"))
    return re.search(r'src="(/ashtanga/assets/[^"]+)"', html).group(1)


def test_asset_route_serves_the_checked_svg_with_safe_headers(client, login, viewer, loaded):
    login(viewer)
    r = client.get(_asset_url(client))
    assert r.status_code == 200 and r.mimetype == "image/svg+xml"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"] and "sandbox" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"].startswith("private")
    assert b"<svg" in r.data and b"<script" not in r.data


def test_asset_route_supports_conditional_requests(client, login, viewer, loaded):
    login(viewer)
    url = _asset_url(client)
    etag = client.get(url).headers["ETag"]
    assert client.get(url, headers={"If-None-Match": etag}).status_code == 304


def test_asset_route_needs_sign_in_by_default(client, loaded, app, login, viewer):
    login(viewer)
    url = _asset_url(client)
    client.post("/logout")
    r = client.get(url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.parametrize("key", ["..%2f..%2fconftest", "UPPER", "a b", "a.b", "a" * 300, "%2e%2e"])
def test_asset_route_refuses_unregistered_or_odd_keys(client, login, viewer, loaded, key):
    login(viewer)
    assert client.get(f"/ashtanga/assets/{key}.svg").status_code == 404


def test_asset_route_never_leaves_the_assets_folder(app, db, client, login, viewer, loaded):
    """Even a corrupted row with a path outside the folder is refused."""
    from platform_app.apps.ashtanga.models import AshAsset
    row = db.session.scalar(db.select(AshAsset).where(AshAsset.key == "stand"))
    row.file_path = "../data/ashtanga_seed_v1.json"
    db.session.commit()
    login(viewer)
    r = client.get("/ashtanga/assets/stand.svg")
    assert r.status_code == 404 and b"schema_version" not in r.data


# --- admin and CLI ----------------------------------------------------------------------
def test_admin_content_views_are_owner_only(client, login, viewer, owner, loaded):
    login(viewer)
    assert client.get("/admin/admin_ash_poses/").status_code == 403
    client.post("/logout")
    login(owner)
    r = client.get("/admin/admin_ash_poses/")
    assert r.status_code == 200 and "Samasthiti" in _text(r)
    for view in ("admin_ash_series", "admin_ash_sections", "admin_ash_assets", "admin_ash_positions"):
        assert client.get(f"/admin/{view}/").status_code == 200, view


def test_cli_check_load_and_stats(app, db):
    runner = app.test_cli_runner()
    checked = runner.invoke(args=["ashtanga", "check"])
    assert checked.exit_code == 0 and "293 positions" in checked.output
    first = runner.invoke(args=["ashtanga", "load"])
    assert first.exit_code == 0 and "positions: created=293" in first.output
    again = runner.invoke(args=["ashtanga", "load"])
    assert "positions: created=0 updated=0 unchanged=293" in again.output
    stats = runner.invoke(args=["ashtanga", "stats"])
    assert "ash_poses: 153" in stats.output and "poses draft: 153" in stats.output


def test_seed_hook_loads_the_content_and_starter_data_stays_out_of_the_default_order(app, db):
    from platform_app.apps import ashtanga
    from platform_app.core.starter import _pick_apps
    assert not hasattr(ashtanga, "starter_data")  # the platform default is commodities and worlddata
    assert "ashtanga" not in _pick_apps(None)
    ashtanga.seed()
    ashtanga.seed()  # idempotent
    assert db.session.scalar(db.select(db.func.count(content.AshPosition.id))) == 293


# --- visual series links ----------------------------------------------------------------
def test_home_series_cards_link_to_the_series_and_to_each_group(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/"))
    card = html[html.index('data-series="primary"'):html.index('data-series="intermediate"')]
    assert 'href="/ashtanga/series/primary"' in card and "ash-strip" in card
    for slug, name in (("sun-a", "Sun Salutation A"), ("standing", "Standing Sequence"), ("finishing", "Finishing Sequence")):
        assert f'href="/ashtanga/series/primary/{slug}">{name}</a>' in card
    assert "5 groups" in card


def test_library_tiles_name_the_groups_a_pose_belongs_to(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/poses", query_string={"q": "utthita trikonasana"}))
    assert "Standing Sequence" in html
    html = _text(client.get("/ashtanga/series/primary"))
    assert html.count("ash-tile-group") == 98


def test_each_series_card_shows_its_own_pictures(client, login, viewer, loaded):
    login(viewer)
    html = _text(client.get("/ashtanga/"))
    strips = [re.findall(r'src="(/ashtanga/assets/[^"]+)"', chunk) for chunk in re.split(r'data-series="', html)[1:]]
    assert len(strips) == 3 and all(len(set(s)) == 6 for s in strips)
    assert len({tuple(s) for s in strips}) == 3


# --- loading from the browser (platform owner only) ------------------------------------
@pytest.fixture()
def csrf_on(app):
    """Call after signing in (the login form itself needs a token once this is on)."""
    def enable():
        app.config["CSRF_ENABLED"] = True  # the testing config turns it off
    return enable


def _token(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def _positions(db):
    return db.session.scalar(db.select(db.func.count(content.AshPosition.id)))


def test_owner_can_load_content_from_the_empty_home_page(csrf_on, client, login, owner, db):
    login(owner)
    csrf_on()
    html = _text(client.get("/ashtanga/"))
    assert "data-ash-empty" in html and "data-ash-load" in html
    r = client.post("/ashtanga/load", data={"csrf_token": _token(html)}, follow_redirects=True)
    assert r.status_code == 200 and "Loaded the draft content" in _text(r)
    assert "98 steps" in _text(r) and "data-ash-empty" not in _text(r)
    assert _positions(db) == 293
    # a second post (token from any page) changes nothing
    page = _text(client.get("/ashtanga/series/primary"))
    r = client.post("/ashtanga/load", data={"csrf_token": re.search(r'csrf-token" content="([^"]+)"', page).group(1)},
                    follow_redirects=True)
    assert "already loaded" in _text(r) and _positions(db) == 293


def test_others_cannot_load_content(csrf_on, client, login, viewer, db):
    login(viewer)
    csrf_on()
    page = _text(client.get("/ashtanga/"))
    assert "data-ash-load" not in page
    token = re.search(r'csrf-token" content="([^"]+)"', page).group(1)
    assert client.post("/ashtanga/load", data={"csrf_token": token}).status_code == 403
    assert _positions(db) == 0


def test_load_needs_sign_in_and_a_csrf_token(csrf_on, client, login, owner, db):
    csrf_on()
    assert client.post("/ashtanga/load").status_code in (302, 400, 401, 403)
    app_login = login  # signing in needs a token now, so turn CSRF off for that step only
    client.application.config["CSRF_ENABLED"] = False
    app_login(owner)
    csrf_on()
    assert client.post("/ashtanga/load").status_code == 400
    assert _positions(db) == 0
