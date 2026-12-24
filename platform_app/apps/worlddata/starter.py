"""World Data starter data: the four research theses, for production.

Reuses the text in seed_data.py word for word for claims, falsifiers and related edges. Titles
drop the " (fake seed)" suffix and summaries drop the "for demo use only" sentence. No evidence
(the seed notes are fake), no feeds or news, no fake series. Macro series are definitions only.
"""
import re

from platform_app.core.extensions import db
from platform_app.core.starter import STARTER_LABEL, check_clean, label_series

_TITLE_SUFFIX = " (fake seed)"
_DEMO_SENTENCE = re.compile(
    r"\s*Seeded (?:from (?P<src>.+?) )?for demo(?: use only)?(?:; no exchange APIs)?\.\s*$")
# Real (non fake) sources only; links attach when the series row exists.
REAL_LINK_SOURCES = frozenset({"fred", "derived", "bls", "eia"})


def starter_title(seed_title: str) -> str:
    if not seed_title.endswith(_TITLE_SUFFIX):
        raise ValueError(f"unexpected seed title {seed_title!r}")
    return seed_title[: -len(_TITLE_SUFFIX)]


def starter_summary(seed_summary: str) -> str:
    m = _DEMO_SENTENCE.search(seed_summary)
    if m is None:
        raise ValueError("seed summary has no demo sentence to drop; review starter text")
    body = seed_summary[: m.start()]
    if m.group("src"):
        body += f" From {m.group('src')}."
    return f"{body} Source: {STARTER_LABEL}."


def starter_theses() -> list:
    """[(thesis_dict, claims, real_series_prefs)] built from SEEDED_THESES."""
    from platform_app.apps.worlddata.seed_data import SEEDED_THESES
    out = []
    for thesis_dict, claims, prefs, _evidence in SEEDED_THESES:
        t = dict(thesis_dict, title=starter_title(thesis_dict["title"]),
                 summary=starter_summary(thesis_dict["summary"]))
        check_clean(t["title"], t["summary"], *(c[0] for c in claims))
        out.append((t, claims, [p for p in prefs if p[0] in REAL_LINK_SOURCES]))
    return out


def starter_edges() -> list:
    from platform_app.apps.worlddata.seed_data import RELATED_EDGES
    edges = [(f, t, role, f"{note} Source: {STARTER_LABEL}." if note else f"Source: {STARTER_LABEL}.")
             for f, t, role, note in RELATED_EDGES]
    check_clean(*(e[3] for e in edges))
    return edges


def _count(model, ws_id) -> int:
    return db.session.execute(
        db.select(db.func.count(model.id)).where(model.workspace_id == ws_id)).scalar()


def load(workspace=None) -> dict:
    from platform_app.apps.worlddata import _ensure_series_links, _ensure_thesis
    from platform_app.apps.worlddata.macro_series import MACRO_DEFINITIONS, SPREAD_EXTERNAL_ID, SPREAD_SOURCE
    from platform_app.apps.worlddata.macro_series import ensure_macro_series
    from platform_app.apps.worlddata.models.claim import Claim
    from platform_app.apps.worlddata.models.related_thesis import RelatedThesis
    from platform_app.apps.worlddata.models.series_link import SeriesLink
    from platform_app.apps.worlddata.models.thesis import Thesis
    from platform_app.core.models import Series
    from platform_app.core.workspaces import ensure_default_workspace

    theses, edges = starter_theses(), starter_edges()  # checked before any write
    ws = workspace if workspace is not None else ensure_default_workspace()
    keys = [("fred", ext) for ext, *_ in MACRO_DEFINITIONS] + [(SPREAD_SOURCE, SPREAD_EXTERNAL_ID)]

    def existing_series():
        return {(s.source, s.external_id): s for s in db.session.execute(db.select(Series)).scalars()
                if (s.source, s.external_id) in keys}

    before_series = set(existing_series())
    before = {m: _count(m, ws.id) for m in (Thesis, Claim, RelatedThesis, SeriesLink)}
    ensure_macro_series()  # definitions only; commits; no network, no observations
    from platform_app.core.data.observations import latest_date
    new_series = len(set(existing_series()) - before_series)
    for series in existing_series().values():
        # A definition with no observations is starter content. recompute_yield_spread()
        # rewrites the spread's meta on every call, so the label is put back each run.
        if latest_date(series.id) is None:
            label_series(series)
    by_domain = {}
    for thesis_dict, claims, prefs in theses:
        thesis = _ensure_thesis(ws, thesis_dict, claims)
        _ensure_series_links(ws, thesis, prefs)
        by_domain[thesis.domain] = thesis
    for from_domain, to_domain, role, note in edges:
        frm, to = by_domain[from_domain], by_domain[to_domain]
        exists = db.session.execute(db.select(RelatedThesis.id).where(
            RelatedThesis.workspace_id == ws.id, RelatedThesis.from_thesis_id == frm.id,
            RelatedThesis.to_thesis_id == to.id).limit(1)).first()
        if not exists:
            db.session.add(RelatedThesis(workspace_id=ws.id, from_thesis_id=frm.id,
                                         to_thesis_id=to.id, role=role, note=note))
    db.session.flush()
    after = {m: _count(m, ws.id) for m in before}
    return {"theses": after[Thesis] - before[Thesis], "claims": after[Claim] - before[Claim],
            "edges": after[RelatedThesis] - before[RelatedThesis],
            "series_links": after[SeriesLink] - before[SeriesLink], "series": new_series}
