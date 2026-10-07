"""Proxy mappings in the C4 catalog are labeled as placeholders, in code and on the page."""
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.sources import CATALOG, PLACEHOLDER_PROXIES, placeholder_note
from platform_app.core.testing import make_row

KNOWN_PROXIES = {"Example Flour (fake)", "Example Butter (fake)", "Example Milk (fake)",
                 "Example Eggs (fake)", "Example Diesel (fake)", "Example Lumber (fake)",
                 "Example Yeast (fake)", "Example Salt (fake)"}


def test_every_proxy_mapping_is_labeled():
    names = {r[0] for r in CATALOG}
    assert KNOWN_PROXIES <= names and set(PLACEHOLDER_PROXIES) == KNOWN_PROXIES
    assert placeholder_note("Example Lumber (fake)").startswith("iron ore")
    assert placeholder_note("Example Copper (fake)") is None          # a real match


def test_detail_page_shows_placeholder_label(client, login, viewer, db):
    lumber = make_row(Commodity, name="Example Lumber (fake)", category="softs", unit="dmtu",
                      series_source="pinksheet", series_key="IRON_ORE")
    copper = make_row(Commodity, name="Example Copper (fake)", category="metals", unit="mt",
                      series_source="pinksheet", series_key="COPPER")
    login(viewer)
    html = client.get(f"/commodities/{lumber.id}").data.decode()
    assert "data-placeholder-source" in html and "Placeholder source" in html and "IRON_ORE" in html
    assert "data-placeholder-source" not in client.get(f"/commodities/{copper.id}").data.decode()
