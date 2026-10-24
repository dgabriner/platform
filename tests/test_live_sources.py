"""Free-source refresh and provenance. Recorded HTTP only; no live network."""
import math
from pathlib import Path

import pytest
from flask import render_template_string

from platform_app.core.badges import data_badge
from platform_app.core.connectors import get_connector
from platform_app.core.connectors.bls import BlsConnector
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.bls_demo_seed import ensure_bls_cpi_demo
from platform_app.core.data.fake_seed import ensure_fake_series
from platform_app.core.data.provenance import is_example_series, series_badge
from platform_app.core.data.sources_refresh import LiveSpec, plan_catalog, refresh_enabled_sources
from platform_app.core.extensions import db
from platform_app.core.models import Observation, Series
from platform_app.core.utils import utcnow

BLS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "bls" / "v1_CUUR0000SA0.json"
V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data"
CPI = "CUUR0000SA0"


def _bls(app, series_id, *, status=200, json_body=None, json_file=None):
    fake = FakeTransport()
    fake.add(f"/publicAPI/v1/timeseries/data/{series_id}", status=status,
             json_body=json_body, json_file=json_file)
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    return fake


def _values(series_id):
    rows = db.session.execute(db.select(Observation).filter_by(series_id=series_id)).scalars().all()
    return {row.value for row in rows}


def test_catalog_plan_refreshes_keyless_and_skips_keyed(app):
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    rows = {r["key"]: r for r in plan_catalog()}
    assert rows["bls:CUUR0000SA0"]["action"] == "refresh"
    assert rows["pinksheet:CRUDE_BRENT"]["action"] == "refresh"
    assert rows["fred:DGS10"]["action"] == "skip"
    assert "FRED_API_KEY" in rows["fred:DGS10"]["reason"]
    assert rows["eia:PET.EMM_EPM0_PTE_NUS_DPG.W"]["action"] == "skip"
    assert any(key.startswith("usda:") and row["action"] == "skip" for key, row in rows.items())
    assert not get_connector("tiingo").is_configured()
    assert all(row["source"] != "tiingo" for row in rows.values())
    assert not any("key=" in (row["reason"] or "") for row in rows.values())


def test_fake_seed_is_example_and_repairs_an_existing_row(app, db):
    bare = Series(source="fake", external_id="FAKE-WHEAT-DEMO", title="Wheat", meta={})
    db.session.add(bare)
    db.session.commit()
    ensure_fake_series(commit=True)
    wheat = db.session.execute(
        db.select(Series).filter_by(source="fake", external_id="FAKE-WHEAT-DEMO")).scalar_one()
    assert wheat.meta["example"] is True and wheat.meta["fake"] is True
    assert is_example_series(wheat) and data_badge(wheat).state == "example data"


def test_bls_demo_fixture_stays_example_after_its_own_refresh(app, db):
    series = ensure_bls_cpi_demo(commit=True)
    assert series.meta["example"] is True
    assert data_badge(series).state == "example data"
    assert series.last_fetched is not None


def test_recorded_bls_refresh_is_one_window_and_clears_example(app, db):
    fake = _bls(app, CPI, json_file=str(BLS_FIXTURE))
    first = refresh_enabled_sources(only=[("bls", CPI)], hooks=False)
    assert first["failed"] == [] and first["ok"][0]["upserted"] > 0
    series = db.session.execute(db.select(Series).filter_by(source="bls", external_id=CPI)).scalar_one()
    assert data_badge(series) is None and series.last_fetched is not None
    windows = [c[2]["startyear"] for c in fake.calls if c[2].get("startyear")]
    assert windows == [str(utcnow().year - 9)]
    series.title = "CPI-U all items"
    series.meta = {**(series.meta or {}), "example": True, "source_url": "https://data.bls.gov/timeseries/" + CPI}
    db.session.commit()
    second = refresh_enabled_sources(only=[("bls", CPI)], hooks=False)
    assert second["ok"][0]["upserted"] == 0
    db.session.refresh(series)
    assert "example" not in (series.meta or {})
    assert data_badge(series) is None
    assert series.meta.get("source_url")


@pytest.mark.parametrize("raw,kept", [
    ("nan", False),
    ("inf", False),
    ("1e400", False),
    ("-1", True),
])
def test_recorded_bls_refresh_parses_finite_numbers(app, db, raw, kept):
    _bls(app, CPI, json_body={
        "status": "REQUEST_SUCCEEDED", "message": [],
        "Results": {"series": [{"seriesID": CPI, "data": [
            {"year": "2026", "period": "M01", "value": raw},
            {"year": "2026", "period": "M02", "value": "4.2"},
        ]}]},
    })
    report = refresh_enabled_sources(only=[("bls", CPI)], hooks=False)
    assert report["failed"] == [], report
    series = db.session.execute(db.select(Series).filter_by(source="bls", external_id=CPI)).scalar_one()
    values = _values(series.id)
    assert 4.2 in values
    assert (-1.0 in values) is kept
    assert all(math.isfinite(v) for v in values)


def test_oversized_body_fails_that_series_and_stores_nothing(app, db, monkeypatch):
    monkeypatch.setattr(BlsConnector, "max_body_bytes", 80)
    _bls(app, CPI, json_file=str(BLS_FIXTURE))
    report = refresh_enabled_sources(only=[("bls", CPI)], hooks=False)
    assert report["ok"] == []
    assert "byte cap" in report["failed"][0]["error"]
    series = db.session.execute(db.select(Series).filter_by(source="bls", external_id=CPI)).scalar_one()
    assert _values(series.id) == set()


def test_one_bls_failure_does_not_stop_the_next(app, db):
    fake = FakeTransport()
    fake.add("/publicAPI/v1/timeseries/data/CUUR0000SA0", status=503)
    fake.add("/publicAPI/v1/timeseries/data/LNS14000000", json_body={
        "status": "REQUEST_SUCCEEDED", "message": [],
        "Results": {"series": [{"seriesID": "LNS14000000", "data": [
            {"year": "2026", "period": "M01", "value": "4.2"},
        ]}]},
    })
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    report = refresh_enabled_sources(
        only=[("bls", "CUUR0000SA0"), ("bls", "LNS14000000")], hooks=False)
    failed = {row["key"] for row in report["failed"]}
    ok = {row["key"] for row in report["ok"]}
    assert "bls:CUUR0000SA0" in failed
    assert "bls:LNS14000000" in ok
    assert all(call[1].startswith(V1) for call in fake.calls)


def test_network_off_does_not_fetch(app, db):
    app.extensions.pop("connector_transport", None)
    assert app.config["CONNECTOR_ALLOW_NETWORK"] is False
    report = refresh_enabled_sources(only=[("bls", CPI)], hooks=False)
    assert report["ok"] == []
    assert "CONNECTOR_ALLOW_NETWORK" in report["failed"][0]["error"]
    series = db.session.execute(db.select(Series).filter_by(source="bls", external_id=CPI)).scalar_one()
    assert series.last_fetched is None
    assert _values(series.id) == set()


def test_hook_error_does_not_stop_the_other_hook(app, db, monkeypatch):
    monkeypatch.setattr("platform_app.core.data.sources_refresh.CATALOG", ())
    calls = []

    def boom():
        raise RuntimeError("hook broke")

    def finish():
        calls.append("finish")
        return {"feeds": 0, "added": 0, "errors": 0}

    def collect(part, attr, names=None):
        if part == "refresh" and attr == "prepare":
            return [boom]
        if part == "refresh" and attr == "finish":
            return [finish]
        return []

    monkeypatch.setattr("platform_app.core.data.sources_refresh.collect", collect)
    report = refresh_enabled_sources()
    assert report["failed"] == [] and report["ok"] == []
    assert calls == ["finish"]
    assert any("hook broke" in (note.get("error") or "") for note in report["hooks"])


def test_refresh_sources_command_replays_the_fixture(app, db, monkeypatch):
    monkeypatch.setattr(
        "platform_app.core.data.sources_refresh.CATALOG",
        (LiveSpec("bls", CPI, "CPI-U all items", initial_years=10),),
    )
    _bls(app, CPI, json_file=str(BLS_FIXTURE))
    res = app.test_cli_runner().invoke(args=["data", "refresh-sources"])
    assert res.exit_code == 0, res.output
    assert "bls:CUUR0000SA0 ok" in res.output
    assert "refresh-sources: 1 ok" in res.output


def test_refresh_sources_command_stays_offline(app, db, monkeypatch):
    monkeypatch.setattr(
        "platform_app.core.data.sources_refresh.CATALOG",
        (LiveSpec("bls", CPI, "CPI-U all items"),),
    )
    res = app.test_cli_runner().invoke(args=["data", "refresh-sources"])
    assert res.exit_code == 1
    assert "CONNECTOR_ALLOW_NETWORK" in res.output
    assert "BLS_API_KEY=" not in res.output


def test_provenance_macro_uses_data_badge(app):
    with app.test_request_context("/"):
        example = render_template_string(
            '{% from "macros/provenance.html" import provenance_badge, updated_at %}'
            '{{ provenance_badge(series) }}{{ updated_at(none) }}',
            series=Series(source="bls", external_id="X", title="X", meta={"example": True}),
            none=None,
        )
        recorded = render_template_string(
            '{% from "macros/provenance.html" import provenance_badge %}'
            '{{ provenance_badge(series) }}',
            series=Series(source="bls", external_id="Y", title="Y",
                          meta={"source": "BLS", "recorded_at": "2026-10-01"}),
        )
        live = render_template_string(
            '{% from "macros/provenance.html" import provenance_badge %}'
            '{{ provenance_badge(series) }}',
            series=Series(source="bls", external_id="Z", title="Z", meta={"source_url": "https://bls.gov"}),
        )
    assert 'data-data-badge="example data"' in example
    assert "recorded" in recorded and "BLS" in recorded and "2026-10-01" in recorded
    assert "data-data-badge" not in live


def test_fake_source_without_the_flag_still_badges_example():
    row = Series(source="fake", external_id="FAKE-X", title="x", meta={})
    assert is_example_series(row)
    assert series_badge(row).state == "example data"
