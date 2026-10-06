"""Real estate deal calculator (fake sample data, no network)."""
from platform_app.apps.realestate.deals import monthly_payment, shortlist_deals
from platform_app.apps.realestate.models.property import Property
from platform_app.core.extensions import db
from platform_app.core.testing import make_row


def test_monthly_payment_standard_amortization():
    # 300k loan, 6% for 30y ~ $1798.65
    p = monthly_payment(300_000, 6.0, 30)
    assert p is not None and 1790 < p < 1810


def test_shortlist_sorted_by_best_value_excludes_passed(app, db):
    cheap = make_row(Property, name="Cheap (fake)", status="watching", price=100_000, acreage=10,
                     down_payment_pct=20, loan_rate_pct=6.5, loan_term_years=30)
    pricey = make_row(Property, name="Pricey (fake)", status="new", price=500_000, acreage=10,
                      down_payment_pct=20, loan_rate_pct=6.5, loan_term_years=30)
    make_row(Property, name="Passed (fake)", status="passed", price=50_000, acreage=10)
    result = shortlist_deals([cheap, pricey])
    assert result["count"] == 2
    assert result["rows"][0]["property"].name == "Cheap (fake)"
    assert result["rows"][0]["monthly_payment"] is not None
    assert result["median_ppa"] == 30_000.0  # (10k + 50k) / 2


def test_home_shows_deal_calculator(client, login, viewer, app, db):
    from platform_app.apps.realestate import seed
    seed()
    db.session.commit()
    login(viewer)
    html = client.get("/realestate/").data.decode()
    assert 'data-deal-calculator' in html and "Deal calculator" in html
    assert 'data-row="deal"' in html
