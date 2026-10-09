"""Macro dashboard on the portfolio home (C5): macro series already in the store.

Tiles show stored observations only (never the network). A registered series with no
observations yet is shown as waiting on a live fetch, not with a placeholder number.
Series are global, so the same tiles show in every workspace. A series that is not in the
store yet is left out.
"""
from platform_app.core.data.summary import series_price_summary
from platform_app.core.extensions import db

# (source, external_id, label)
MACRO_SERIES = (
    ("bls", "CUUR0000SA0", "CPI-U, all items (BLS)"),
    ("fred", "CPIAUCSL", "CPI, all items (FRED)"),
    ("fred", "PCEPILFE", "Core PCE price index (FRED)"),
    ("fred", "UNRATE", "Unemployment rate (FRED)"),
    ("fred", "DGS2", "2-year Treasury yield (FRED)"),
    ("fred", "DGS10", "10-year Treasury yield (FRED)"),
    ("derived", "DGS10_MINUS_DGS2", "10y minus 2y Treasury spread"),
    ("fred", "FEDFUNDS", "Fed funds rate (FRED)"),
    ("fred", "A191RL1Q225SBEA", "Real GDP growth (FRED)"),
    ("fred", "INDPRO", "Industrial production (FRED)"),
    ("fred", "DTWEXBGS", "US dollar index (FRED)"),
    ("fred", "DCOILWTICO", "WTI crude (FRED)"),
    ("fred", "DCOILBRENTEU", "Brent crude (FRED)"),
    ("fred", "DHHNGSP", "Henry Hub natural gas (FRED)"),
    ("fake", "FAKE-CRUDE-DEMO", "Example crude oil (fake demo series)"),
)


def macro_tiles() -> list[dict]:
    """Latest value for each MACRO_SERIES entry that is stored, or a waiting row if it has none."""
    from platform_app.core.models import Series
    wanted = {(src, ext): label for src, ext, label in MACRO_SERIES}
    rows = db.session.execute(db.select(Series).where(
        Series.source.in_({s for s, _ in wanted}), Series.external_id.in_({e for _, e in wanted}))).scalars()
    found = {(s.source, s.external_id): s for s in rows if (s.source, s.external_id) in wanted}
    tiles = []
    for src, ext, label in MACRO_SERIES:
        s = found.get((src, ext))
        if s is None:
            continue
        summary = series_price_summary(s.id)
        if summary is None:
            waiting = "Waiting on source series" if src == "derived" else "Waiting on a live fetch"
            tiles.append({"series": s, "label": label, "units": s.units, "latest": None,
                          "latest_date": None, "change_1y_pct": None, "waiting": waiting})
            continue
        tiles.append({"series": s, "label": label, "units": s.units, "latest": summary["latest"],
                      "latest_date": summary["latest_date"], "change_1y_pct": summary["change_1y_pct"],
                      "waiting": None})
    return tiles
