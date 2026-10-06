"""`flask data` commands (offline)."""
from tests.data_helpers import offline_fred


def test_cli_flow(app, db):
    runner = app.test_cli_runner()
    out = runner.invoke(args=["data", "connectors"]).output
    assert "fred" in out and "NOT CONFIGURED" in out and "FRED_API_KEY" in out
    res = runner.invoke(args=["data", "add-series", "fred", "DGS10", "--every", "1d", "--refresh"])
    assert "Added series" in res.output and "not configured" in res.output and "Refresh every 1d" in res.output
    res = runner.invoke(args=["data", "refresh", "DGS10"])
    assert res.exit_code == 1 and "not configured" in res.output

    offline_fred(app)
    assert "configured" in runner.invoke(args=["data", "connectors"]).output
    res = runner.invoke(args=["data", "refresh", "fred:DGS10"])
    assert res.exit_code == 0 and "fetched=5 upserted=5" in res.output, res.output
    out = runner.invoke(args=["data", "series"]).output
    assert "fred:DGS10" in out and "obs=5" in out and "every 1d" in out and "Market Yield" in out
    out = runner.invoke(args=["data", "runs"]).output
    assert "not_configured" in out and " ok " in out
    assert "2026-10-02  4.09" in runner.invoke(args=["data", "observations", "DGS10"]).output
    assert "paused" in runner.invoke(args=["data", "schedule", "DGS10", "--pause"]).output
    assert "every 6h" in runner.invoke(args=["data", "schedule", "DGS10", "--every", "6h", "--resume"]).output
    assert "manual" in runner.invoke(args=["data", "schedule", "DGS10", "--remove"]).output
    res = runner.invoke(args=["data", "refresh", "--all", "--enqueue"])
    assert "Enqueued job" in res.output
    assert "Enqueued 0" in runner.invoke(args=["data", "refresh", "--due"]).output
    res = runner.invoke(args=["data", "add-series", "nope", "X"])
    assert res.exit_code != 0 and "Unknown connector" in res.output
    assert runner.invoke(args=["data", "refresh", "NOPE"]).exit_code != 0
