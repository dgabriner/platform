"""`flask starter-data`: real content only, idempotent, never touches dev seed paths. Offline.

Runs on whatever engine the suite uses (SQLite by default; Postgres with
ENV_FILE=.env.postgres REQUIRE_DB_ENGINE=postgresql)."""
from pathlib import Path

import pytest

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.starter import WATCHLIST
from platform_app.apps.worlddata.macro_series import MACRO_DEFINITIONS
from platform_app.apps.worlddata.models.claim import Claim
from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.related_thesis import RelatedThesis
from platform_app.apps.worlddata.models.series_link import SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import RELATED_EDGES, SEEDED_THESES
from platform_app.apps.worlddata.starter import starter_summary
from platform_app.core import registry
from platform_app.core.config import BASE_DIR
from platform_app.core.connectors.pinksheet import SERIES as PINKSHEET_SERIES
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.models import Observation, Series
from platform_app.core.starter import STARTER_LABEL, FORBIDDEN_WORDS, StarterError, check_clean

ROOT = Path(BASE_DIR)
TITLES = [
    "Oil more scarce, valuable, costly, and volatile",
    "Higher for longer: sticky inflation vs cut cycle",
    "BTC as leveraged liquidity risk asset",
    "Container shipping stays route-constrained and volatile",
]
TABLES = (Thesis, Claim, RelatedThesis, SeriesLink, Evidence, Feed, NewsItem, Commodity, Series, Observation)


def _run(app, *args):
    app.extensions["connector_transport"] = FakeTransport()  # any HTTP request fails the test
    return app.test_cli_runner().invoke(args=["starter-data", *args])


def _counts(db):
    return {m.__name__: db.session.execute(db.select(db.func.count()).select_from(m)).scalar() for m in TABLES}


def _all_text(db):
    out = []
    for t in db.session.execute(db.select(Thesis)).scalars():
        out += [t.title, t.summary]
    out += list(db.session.execute(db.select(Claim.text)).scalars())
    out += list(db.session.execute(db.select(RelatedThesis.note)).scalars())
    for c in db.session.execute(db.select(Commodity)).scalars():
        out += [c.name, c.notes]
    return out


def test_loads_the_four_theses_word_for_word_with_no_fake_rows(app, db):
    res = _run(app)
    assert res.exit_code == 0, res.output
    theses = {t.title: t for t in db.session.execute(db.select(Thesis)).scalars()}
    assert sorted(theses) == sorted(TITLES)
    for (seed_thesis, claims, _prefs, _ev), title in zip(SEEDED_THESES, TITLES):
        t = theses[title]
        assert t.domain == seed_thesis["domain"] and t.status == seed_thesis["status"]
        assert t.summary.endswith(f"Source: {STARTER_LABEL}.")
        got = sorted((c.text, c.kind, c.expected_effect, c.sort_order) for c in t.claims)
        assert got == sorted(claims)  # every claim and falsifier, word for word
    edges = db.session.execute(db.select(RelatedThesis)).scalars().all()
    assert len(edges) == len(RELATED_EDGES) == 8
    assert all(e.note.endswith(f"Source: {STARTER_LABEL}.") for e in edges)
    for text in _all_text(db):
        assert text and not FORBIDDEN_WORDS.search(text), text
    counts = _counts(db)
    assert counts["Evidence"] == counts["Feed"] == counts["NewsItem"] == counts["Observation"] == 0
    series = db.session.execute(db.select(Series)).scalars().all()
    assert {s.source for s in series} <= {"fred", "derived", "pinksheet", "eia", "usda", "bls"}  # test-change: BLS retail starter rows
    assert all(not (s.meta or {}).get("example") for s in series)
    assert all((s.meta or {}).get("source_label") == STARTER_LABEL for s in series)
    keys = {(s.source, s.external_id) for s in series}
    assert {("fred", ext) for ext, *_ in MACRO_DEFINITIONS} | {("derived", "DGS10_MINUS_DGS2")} <= keys
    links = db.session.execute(db.select(SeriesLink)).scalars().all()
    assert links and all(link.series.source in {"fred", "derived"} for link in links)


def test_second_run_adds_nothing(app, db):
    assert _run(app).exit_code == 0
    first = _counts(db)
    res = _run(app)
    assert res.exit_code == 0, res.output
    assert _counts(db) == first
    lines = res.output.strip().splitlines()
    assert len(lines) == 2
    values = [kv.split("=")[1] for line in lines for kv in line.split(": ", 1)[1].split()]
    assert values and set(values) == {"0"}, res.output
    spread = db.session.execute(db.select(Series).filter_by(source="derived")).scalar_one()
    assert spread.meta["source_label"] == STARTER_LABEL  # put back after recompute_yield_spread


def test_production_never_calls_dev_seed_paths(app, db, monkeypatch):
    app.config["ENV_NAME"] = "production"

    def forbidden(*args, **kwargs):
        raise AssertionError("starter-data called a dev seed path")

    for target in ("platform_app.core.data.fake_seed.ensure_fake_series",
                   "platform_app.core.data.ensure_fake_series",
                   "platform_app.core.alerts.seed.seed_demo",
                   "platform_app.core.data.bls_demo_seed.ensure_bls_cpi_demo",
                   "platform_app.apps.worlddata._ensure_evidence",
                   "platform_app.apps.worlddata._ensure_demo_feeds",
                   "platform_app.apps.worlddata.rss.ingest_feed",
                   "platform_app.apps.commodities.sources.ensure_catalog_series",
                   "platform_app.apps.commodities.sources.link_commodity_source_keys",
                   "platform_app.apps.worlddata.macro_series.load_bundle"):
        monkeypatch.setattr(target, forbidden)
    for pkg in registry.app_packages():
        if hasattr(pkg, "seed"):
            monkeypatch.setattr(pkg, "seed", forbidden)
    res = _run(app)
    assert res.exit_code == 0, (res.output, res.exception)
    assert "theses=4" in res.output and "commodities=27" in res.output  # test-change: 9 verified retail and fertilizer rows


def test_watchlist_ids_all_come_from_this_repo(app, db):
    eia_src = (ROOT / "platform_app/core/connectors/eia.py").read_text()
    eia_fixture = (ROOT / "tests/fixtures/eia/seriesid_gas.json").read_text()
    usda_src = (ROOT / "platform_app/core/connectors/usda.py").read_text()
    fred_ids = {ext for ext, *_ in MACRO_DEFINITIONS}

    def in_repo(source, ext):
        if source == "pinksheet":
            return ext in PINKSHEET_SERIES and ext != "DIESEL_US"  # DIESEL_US is fixture only
        if source == "fred":
            return ext in fred_ids
        if source == "eia":
            return ext in eia_src and ext.split(".")[1] in eia_fixture
        if source == "usda":
            return ext in usda_src
        if source == "bls":
            return (ROOT / "tests/fixtures/bls" / f"v1_{ext}.json").is_file()
        return False

    assert all(in_repo(row[3], row[4]) for row in WATCHLIST)
    assert _run(app, "--apps", "commodities").exit_code == 0
    rows = db.session.execute(db.select(Commodity)).scalars().all()
    assert sorted(c.name for c in rows) == sorted(row[0] for row in WATCHLIST)
    for c in rows:
        assert in_repo(c.series_source, c.series_key), c.name
        assert c.series_id is not None and c.watching
        assert c.alert_above is None and c.alert_below is None
        assert c.notes.startswith(f"Source: {STARTER_LABEL}.")
        s = db.session.get(Series, c.series_id)
        assert (s.source, s.external_id) == (c.series_source, c.series_key)
        assert s.schedule is None and s.meta["source_label"] == STARTER_LABEL
    assert _counts(db)["Observation"] == 0 and _counts(db)["Thesis"] == 0  # --apps limited it


def test_unknown_app_is_refused_before_any_write(app, db):
    before = _counts(db)
    res = _run(app, "--apps", "commodities,nope")
    assert res.exit_code != 0 and "Unknown app 'nope'" in res.output
    assert _counts(db) == before
    res = _run(app, "--apps", "portfolio")
    assert res.exit_code != 0 and "has no starter data" in res.output


def test_seed_like_text_is_refused():
    with pytest.raises(StarterError):
        check_clean("Wheat (fake)")
    with pytest.raises(StarterError):
        check_clean("see https://meta.example/x")
    with pytest.raises(ValueError):
        starter_summary("A summary with no seed sentence at the end.")


def test_existing_fake_series_are_never_linked_or_labeled(app, db):
    """A dev database that ran `flask seed` first: starter links only real series."""
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    assert _run(app).exit_code == 0
    links = db.session.execute(db.select(SeriesLink)).scalars().all()
    assert links and {link.series.source for link in links} <= {"fred", "derived"}
    fake = db.session.execute(db.select(Series).filter_by(source="fake")).scalars().all()
    assert fake and all("source_label" not in (s.meta or {}) for s in fake)


# starter-data-lows (Reviewer Lows on p0-starter-data @ 716934c): the docs say exactly what a
# rerun does. These tests pin that behavior so the docs cannot drift from it.

def test_rerun_after_a_rename_adds_the_starter_row_again(app, db):
    """A rerun matches theses by title and commodities by name, so a renamed starter row is not
    recognized and the original comes back next to it (docs/specs/p0-starter-data.md)."""
    assert _run(app).exit_code == 0
    thesis = db.session.execute(db.select(Thesis).filter_by(title=TITLES[0])).scalar_one()
    thesis.title = "Oil thesis (my wording)"
    commodity = db.session.execute(db.select(Commodity).filter_by(name=WATCHLIST[0][0])).scalar_one()
    commodity.name = "My wheat"
    db.session.commit()
    before = _counts(db)
    res = _run(app)
    assert res.exit_code == 0, res.output
    after = _counts(db)
    assert after["Thesis"] == before["Thesis"] + 1 and after["Commodity"] == before["Commodity"] + 1
    assert db.session.execute(db.select(db.func.count()).select_from(Thesis)
                              .filter_by(title=TITLES[0])).scalar() == 1
    assert db.session.execute(db.select(db.func.count()).select_from(Thesis)
                              .filter_by(title="Oil thesis (my wording)")).scalar() == 1


def test_a_thesis_kept_by_title_gets_no_claims_back(app, db):
    """A rerun never edits a thesis it finds by title: a deleted claim stays deleted."""
    assert _run(app).exit_code == 0
    thesis = db.session.execute(db.select(Thesis).filter_by(title=TITLES[0])).scalar_one()
    claim = db.session.execute(db.select(Claim).filter_by(thesis_id=thesis.id)).scalars().first()
    db.session.delete(claim)
    db.session.commit()
    before = _counts(db)
    assert _run(app).exit_code == 0
    assert _counts(db)["Claim"] == before["Claim"]


def test_an_app_that_fails_keeps_the_apps_before_it_and_a_rerun_finishes(app, db, monkeypatch):
    """Each app commits on its own: when commodities fails before writing (here it raises at
    once), World Data is already committed; a rerun adds only the commodities rows."""
    package = registry.app_package("commodities")
    real = package.starter_data

    def boom():
        raise RuntimeError("commodities failed")

    monkeypatch.setattr(package, "starter_data", boom)
    res = _run(app, "--apps", "worlddata,commodities")
    assert res.exit_code != 0
    db.session.rollback()
    partial = _counts(db)
    assert partial["Thesis"] == 4 and partial["Commodity"] == 0
    monkeypatch.setattr(package, "starter_data", real)
    res = _run(app, "--apps", "worlddata,commodities")
    assert res.exit_code == 0, res.output
    after = _counts(db)
    assert after["Commodity"] == len(WATCHLIST)
    assert {k: v for k, v in after.items() if k not in ("Commodity", "Series")} == \
        {k: v for k, v in partial.items() if k not in ("Commodity", "Series")}
    assert "starter-data worlddata: theses=0 claims=0 edges=0 series_links=0 series=0" in res.output


def test_default_order_failure_part_way_keeps_committed_rows_and_a_rerun_finishes(app, db, monkeypatch):
    """Reviewer Medium on e91750f, run for real: the default order is registry order (commodities,
    then worlddata), and the app that fails may already have committed some rows, because
    add_series() commits each new series. Failing the 10th new series leaves 9 series and the 8
    commodities added before the 9th series commit; World Data never runs. A rerun finishes both
    apps with no duplicates, and a third run adds nothing."""
    from platform_app.core.data import refresh
    from platform_app.core.starter import _pick_apps

    assert _pick_apps(None) == ["commodities", "worlddata"]
    real = refresh.add_series
    calls = {"n": 0}

    def fail_on_tenth(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 10:
            raise RuntimeError("series 10 failed")
        return real(*args, **kwargs)

    monkeypatch.setattr(refresh, "add_series", fail_on_tenth)
    res = _run(app)  # default order, no --apps
    assert res.exit_code != 0 and "series 10 failed" in str(res.exception)
    assert "starter-data commodities:" not in res.output  # the failed app prints no summary
    db.session.rollback()
    partial = _counts(db)
    assert partial["Commodity"] == 8 and partial["Series"] == 9
    assert partial["Thesis"] == partial["Claim"] == partial["RelatedThesis"] == partial["SeriesLink"] == 0

    monkeypatch.setattr(refresh, "add_series", real)
    res = _run(app)
    assert res.exit_code == 0, res.output
    assert f"starter-data commodities: commodities={len(WATCHLIST) - 8} series=" in res.output
    after = _counts(db)
    assert after["Commodity"] == len(WATCHLIST) and after["Thesis"] == 4
    names = list(db.session.execute(db.select(Commodity.name)).scalars())
    assert len(names) == len(set(names)) == len(WATCHLIST)
    keys = [(s.source, s.external_id) for s in db.session.execute(db.select(Series)).scalars()]
    assert len(keys) == len(set(keys))
    res = _run(app)
    assert res.exit_code == 0, res.output
    assert _counts(db) == after


# --- --workspace: load into another workspace (ab1-showcase-real-data) -------------------
def _brokerage_ws(db):
    from platform_app.core.models.workspace import Workspace
    ws = Workspace(slug="brokerage", name="Anonymous Brokerage")
    db.session.add(ws)
    db.session.commit()
    return ws


def _in_ws(db, model, ws_id):
    return db.session.execute(
        db.select(db.func.count()).select_from(model).where(model.workspace_id == ws_id)).scalar()


def test_workspace_option_loads_into_that_workspace_only(app, db):
    from platform_app.core.workspaces import ensure_default_workspace
    default_id = ensure_default_workspace().id
    db.session.commit()
    ws = _brokerage_ws(db)
    res = _run(app, "--workspace", "brokerage")
    assert res.exit_code == 0, res.output
    assert "(workspace brokerage)" in res.output
    assert _in_ws(db, Commodity, ws.id) == len(WATCHLIST)
    assert sorted(db.session.execute(db.select(Thesis.title).filter_by(workspace_id=ws.id)).scalars()) == sorted(TITLES)
    assert _in_ws(db, RelatedThesis, ws.id) == len(RELATED_EDGES)
    for model in (Commodity, Thesis, Claim, RelatedThesis, SeriesLink):
        assert _in_ws(db, model, default_id) == 0, model.__name__
    for text in _all_text(db):
        assert text and not FORBIDDEN_WORDS.search(text), text
    counts = _counts(db)
    assert counts["Evidence"] == counts["Feed"] == counts["NewsItem"] == counts["Observation"] == 0


def test_workspace_option_second_run_adds_nothing(app, db):
    _brokerage_ws(db)
    assert _run(app, "--workspace", "brokerage").exit_code == 0
    first = _counts(db)
    res = _run(app, "--workspace", "brokerage")
    assert res.exit_code == 0, res.output
    assert _counts(db) == first


def test_default_and_workspace_runs_share_series_and_keep_rows_apart(app, db):
    ws = _brokerage_ws(db)
    assert _run(app).exit_code == 0
    series_after_default = _counts(db)["Series"]
    assert _run(app, "--workspace", "brokerage").exit_code == 0
    assert _counts(db)["Series"] == series_after_default  # series are shared, not copied
    assert _in_ws(db, Commodity, ws.id) == len(WATCHLIST)
    assert _counts(db)["Commodity"] == 2 * len(WATCHLIST)


def test_unknown_workspace_is_refused_before_any_write(app, db):
    from platform_app.core.models.workspace import Workspace
    before = _counts(db)
    workspaces = db.session.execute(db.select(db.func.count()).select_from(Workspace)).scalar()
    res = _run(app, "--workspace", "brokerge")
    assert res.exit_code != 0 and "Unknown workspace 'brokerge'" in res.output
    assert _counts(db) == before
    assert db.session.execute(db.select(db.func.count()).select_from(Workspace)).scalar() == workspaces


def test_brokerage_member_sees_the_real_rows_view_only(app, db, client):
    """A phone-and-PIN member opens Commodities and World Data from the brokerage home and sees
    the starter rows of the brokerage workspace."""
    from platform_app.apps.brokerage import services
    member = services.create_member(phone="+14155550177", pin="2468", name="Buyer Person", role="buyer")
    db.session.commit()
    assert _run(app, "--workspace", "brokerage").exit_code == 0
    assert client.post("/brokerage/login", data={"phone": member.phone_e164, "pin": "2468"}).status_code == 302
    html = client.get("/commodities/").get_data(as_text=True)
    assert "Crude oil, Brent" in html and "Cocoa" in html
    html = client.get("/worlddata/").get_data(as_text=True)
    assert TITLES[0] in html
