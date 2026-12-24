"""Month-2 bakery-input basket page and expanded seed."""
from platform_app.apps.commodities import BAKERY_BASKET_CATEGORIES, EXAMPLES
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.data.fake_seed import FAKE_SERIES


def test_bakery_basket_page_lists_seeded_inputs(client, login, viewer, db):
    from platform_app.apps.commodities import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/commodities/basket").get_data(as_text=True)
    assert "data-commodities-basket" in html
    assert "Example Wheat (fake)" in html
    assert "Example Butter (fake)" in html
    assert "Example Natural Gas (fake)" in html
    assert html.count('data-row="basket-commodity"') >= 10


def test_seed_reaches_twenty_plus_commodities(app, db):
    from platform_app.apps.commodities import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=False)
    seed()
    db.session.commit()
    n = db.session.execute(db.select(db.func.count(Commodity.id))).scalar()
    assert n >= 20
    assert len(EXAMPLES) >= 20
    bakeryish = db.session.execute(
        db.select(Commodity).where(
            Commodity.category.in_(sorted(BAKERY_BASKET_CATEGORIES | {"bakery"})))
    ).scalars().all()
    assert len(bakeryish) >= 10
    # Fake series expanded for bakery inputs
    ids = {row[0] for row in FAKE_SERIES}
    assert "FAKE-BUTTER-DEMO" in ids and "FAKE-NATGAS-DEMO" in ids


def test_seed_adds_missing_examples_idempotent(app, db):
    from platform_app.apps.commodities import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=False)
    seed()
    db.session.commit()
    n1 = db.session.execute(db.select(db.func.count(Commodity.id))).scalar()
    seed()
    db.session.commit()
    n2 = db.session.execute(db.select(db.func.count(Commodity.id))).scalar()
    # test-change: seed now also adds 7 BLS retail fixture commodities
    assert n1 == n2 == len(EXAMPLES) + 7


def test_bakery_basket_semantics_copy_is_clear(client, login, viewer, db):
    """Basket page labels itself as a category filter, not a cost-share index."""
    from platform_app.apps.commodities import seed
    from platform_app.core.data.fake_seed import ensure_fake_series
    ensure_fake_series(commit=True)
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/commodities/basket").get_data(as_text=True)
    assert "data-basket-semantics" in html
    assert "category filter" in html
    assert "not a cost-share or weighted index" in html
    assert "no basket weight" in html
    home = client.get("/commodities/").get_data(as_text=True)
    assert "not a cost-share index" in home
