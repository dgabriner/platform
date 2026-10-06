"""Shared helpers for data-layer tests: offline FRED responses."""
import os

from platform_app.core.connectors.testing import FakeTransport

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "fred")
FRED_KEY = "fake-fred-key"


def offline_fred(app, key=FRED_KEY) -> FakeTransport:
    """Configure FRED with a fake key and recorded DGS10 responses; returns the transport."""
    app.config["FRED_API_KEY"] = key
    fake = FakeTransport()
    fake.add("/fred/series", json_file=os.path.join(FIX, "series_DGS10.json"), params={"series_id": "DGS10"})
    fake.add("/fred/series/observations", json_file=os.path.join(FIX, "observations_DGS10.json"),
             params={"series_id": "DGS10"})
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep
    return fake
