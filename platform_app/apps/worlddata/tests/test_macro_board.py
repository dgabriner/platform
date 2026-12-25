"""W2.4 macro board: home grouped by domain with outgoing related counts."""
import re

from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.apps.worlddata.seed_data import (
    BTC_THESIS,
    OIL_THESIS,
    RATES_THESIS,
    RELATED_EDGES,
    SHIPPING_THESIS,
)
from platform_app.core.testing import make_row


def _seed(db):
    from platform_app.apps.worlddata import seed
    seed()
    db.session.commit()


def _expected_outgoing_by_domain():
    """Outgoing RELATED_EDGES counts keyed by from_domain."""
    counts = {}
    for frm, _to, _role, _note in RELATED_EDGES:
        counts[frm] = counts.get(frm, 0) + 1
    return counts


def test_macro_board_groups_seeded_domains(client, login, viewer, db):
    """After seed, home shows domain groups in A-Z order; no (none) group."""
    _seed(db)
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    assert 'data-macro-board' in html and 'data-thesis-list' in html
    groups = re.findall(r'data-domain-group="([^"]+)"', html)
    # test-change: demo seed adds agriculture and fx research projects.
    assert groups == ["agriculture", "crypto", "fx", "oil_energy", "rates", "shipping"]
    assert "(none)" not in groups
    for title in (
        OIL_THESIS["title"], RATES_THESIS["title"],
        BTC_THESIS["title"], SHIPPING_THESIS["title"],
    ):
        assert title in html


def test_macro_board_related_counts_match_seed(client, login, viewer, db):
    """Outgoing related counts on the board match seeded RELATED_EDGES."""
    _seed(db)
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    expected = _expected_outgoing_by_domain()
    by_domain = {
        t.domain: t for t in db.session.execute(db.select(Thesis)).scalars().all()
    }
    for domain, n in expected.items():
        tid = by_domain[domain].id
        # Row carries data-related-count next to the thesis id.
        assert re.search(
            rf'data-id="{tid}"[^>]*>.*?data-related-count="{n}"',
            html,
            re.DOTALL,
        ), f"{domain} thesis {tid} should show related count {n}"
    assert expected["oil_energy"] == 3
    assert expected["shipping"] == 3
    assert expected["rates"] == 1
    assert expected["crypto"] == 1


def test_macro_board_filters_still_work(client, login, viewer, db):
    """Status and domain filters still narrow the board."""
    _seed(db)
    make_row(Thesis, title="Metals aside", status="watching", domain="metals")
    login(viewer)
    html = client.get("/worlddata/?status=active&domain=oil_energy").get_data(as_text=True)
    board = html.split('data-macro-board', 1)[1]
    # test-change: dashboard due-review links sit outside the board and may name other theses.
    assert OIL_THESIS["title"] in board
    assert "Metals aside" not in board
    assert RATES_THESIS["title"] not in board
    groups = re.findall(r'data-domain-group="([^"]+)"', board)
    assert groups == ["oil_energy"]


def test_macro_board_empty_state(client, login, viewer):
    """No theses: empty copy, no domain groups."""
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    assert 'data-macro-empty' in html
    assert 'data-domain-group=' not in html
    assert "No theses yet." in html


def test_macro_board_none_domain_last(client, login, viewer):
    """Empty domain sorts into a trailing (none) group after named domains."""
    make_row(Thesis, title="Zebra none", status="active", domain=None)
    make_row(Thesis, title="Alpha rates", status="active", domain="rates")
    make_row(Thesis, title="Beta crypto", status="active", domain="crypto")
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    groups = re.findall(r'data-domain-group="([^"]+)"', html)
    assert groups == ["crypto", "rates", "(none)"]
    assert "Zebra none" in html and "Alpha rates" in html


def test_macro_board_zero_related_when_no_edges(client, login, viewer):
    """Thesis with no outgoing edges shows related count 0."""
    t = make_row(Thesis, title="Lonely macro", status="active", domain="metals")
    login(viewer)
    html = client.get("/worlddata/").get_data(as_text=True)
    assert re.search(
        rf'data-id="{t.id}"[^>]*>.*?data-related-count="0"',
        html,
        re.DOTALL,
    )
