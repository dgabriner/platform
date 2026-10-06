"""Demo data for watchlists and alerts (`flask seed`, never in production).

Uses the fake series from core.data.fake_seed only. The fake equity index rises about 7.8%
over the last 7 days of its synthetic curve, so the example pct_up rule fires on the first
seed (Commodities Tracker's wheat "above 8" rule fires too when that app is enabled).
Also links the demo BLS CPI series (CUUR0000SA0) onto the example watchlist when present.
Idempotent: adds the examples only when the workspace has no watchlist / no own rule yet;
CPI is added to an existing example watchlist if it is missing.
"""
from platform_app.core.extensions import db

WATCHLIST = ("Example markets (fake)", "Fake demo series. Replace with real ones.",
             ("FAKE-SPY-DEMO", "FAKE-BOND-DEMO", "FAKE-WHEAT-DEMO", "FAKE-CRUDE-DEMO"))
# (name, external_id, kind, threshold, window_days)
RULES = (
    ("Example equity up 5% in a week (fake)", "FAKE-SPY-DEMO", "pct_up", 5.0, 7),
    ("Example bond fund below 35 (fake)", "FAKE-BOND-DEMO", "below", 35.0, None),
)
BLS_CPI = ("bls", "CUUR0000SA0")


def _link_bls_cpi(workspace, watchlist) -> bool:
    """Add BLS CPI to the example watchlist when the series exists and is not linked yet."""
    from platform_app.core.models import Series, WatchlistItem
    bls = db.session.execute(
        db.select(Series).filter_by(source=BLS_CPI[0], external_id=BLS_CPI[1])).scalar()
    if bls is None:
        return False
    already = db.session.execute(
        db.select(WatchlistItem.id).filter_by(
            watchlist_id=watchlist.id, series_id=bls.id).limit(1)).first()
    if already is not None:
        return False
    db.session.add(WatchlistItem(
        workspace_id=workspace.id, watchlist_id=watchlist.id, series_id=bls.id))
    return True


def seed_demo(workspace) -> dict:
    from platform_app.core.data.fake_seed import fake_series_by_key
    from platform_app.core.models import AlertRule, Watchlist, WatchlistItem
    fake = fake_series_by_key()
    added = {"watchlists": 0, "rules": 0, "bls_cpi_linked": 0}
    if not fake:
        return added
    wl = db.session.execute(
        db.select(Watchlist).filter_by(workspace_id=workspace.id).order_by(Watchlist.id).limit(1)
    ).scalar()
    if wl is None:
        name, description, keys = WATCHLIST
        wl = Watchlist(workspace_id=workspace.id, name=name, description=description)
        db.session.add(wl)
        db.session.flush()
        for key in keys:
            if key in fake:
                db.session.add(WatchlistItem(workspace_id=workspace.id, watchlist_id=wl.id,
                                             series_id=fake[key].id))
        added["watchlists"] = 1
    if _link_bls_cpi(workspace, wl):
        added["bls_cpi_linked"] = 1
    own_rule = db.session.execute(db.select(AlertRule.id).where(
        AlertRule.workspace_id == workspace.id, AlertRule.managed_by.is_(None)).limit(1)).first()
    if own_rule is None:
        for name, key, kind, threshold, window in RULES:
            if key in fake:
                db.session.add(AlertRule(workspace_id=workspace.id, name=name, series_id=fake[key].id,
                                         kind=kind, threshold=threshold, window_days=window))
                added["rules"] += 1
    db.session.commit()
    return added
