"""Optional raw response archive: gzip JSON per connector response, redacted, linked to the
ingest run, off by default in tests, and never able to break an ingest. Offline."""
import glob
import json
import os

from platform_app.core.connectors.archive import archive_dir, read_archived
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.refresh import add_series, refresh_series
from tests.data_helpers import FIX, FRED_KEY, offline_fred


def _files(root):
    return sorted(glob.glob(os.path.join(str(root), "**", "*.json.gz"), recursive=True))


def test_off_by_default_in_tests(app, db, tmp_path):
    assert app.config["CONNECTOR_RAW_ARCHIVE"] is False
    app.config["CONNECTOR_RAW_ARCHIVE_DIR"] = str(tmp_path)
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    assert refresh_series(s).status == "ok"
    assert archive_dir() is None and _files(tmp_path) == []


def test_refresh_archives_each_response_redacted_and_linked_to_its_run(app, db, tmp_path):
    app.config.update(CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(tmp_path))
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    run = refresh_series(s)
    assert run.status == "ok" and run.http_requests == 2      # metadata + observations
    files = _files(tmp_path)
    assert len(files) == 2
    assert all(os.sep.join(["fred", ""]) in f for f in files)
    records = [read_archived(f) for f in files]
    assert {r["ingest_run_id"] for r in records} == {run.id}
    assert all(r["status"] == 200 and r["connector"] == "fred" and r["fetched_at"].endswith("Z") for r in records)
    for r in records:
        assert FRED_KEY not in json.dumps(r) and "api_key=***" in r["url"]
    obs = next(r for r in records if "/observations" in r["url"])
    with open(os.path.join(FIX, "observations_DGS10.json")) as fh:
        assert obs["body"] == json.load(fh)                      # the raw payload, parsed


def test_retried_responses_and_echoed_keys_are_archived_safely(app, db, tmp_path):
    app.config.update(CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(tmp_path),
                      FRED_API_KEY=FRED_KEY)
    fake = FakeTransport()
    fake.add("/fred/series", status=503, body=f"upstream busy for key {FRED_KEY}".encode(), times=1)
    fake.add("/fred/series", json_file=os.path.join(FIX, "series_DGS10.json"))
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    s, _, _ = add_series("fred", "DGS10")                       # not a refresh: no ingest run
    assert s.units == "Percent"
    records = sorted((read_archived(f) for f in _files(tmp_path)), key=lambda r: r["fetched_at"])
    assert [r["status"] for r in records] == [503, 200]
    assert records[0]["body"] == "upstream busy for key ***"   # non-JSON kept as redacted text
    assert all(r["ingest_run_id"] is None for r in records)
    assert all(f.split(os.sep)[-1].split("-")[1] == "adhoc" for f in _files(tmp_path))


def test_archive_write_failure_does_not_break_the_ingest(app, db, tmp_path, caplog):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    app.config.update(CONNECTOR_RAW_ARCHIVE=True, CONNECTOR_RAW_ARCHIVE_DIR=str(blocker))
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    run = refresh_series(s)
    assert run.status == "ok" and run.rows_upserted == 5
    assert "raw response archive write failed" in caplog.text


def test_default_location_is_under_instance(app):
    app.config["CONNECTOR_RAW_ARCHIVE"] = True
    assert archive_dir() == os.path.join(app.instance_path, "raw_archive")
