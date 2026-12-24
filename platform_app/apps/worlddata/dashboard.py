"""Intelligence dashboard signals. Prefer review queues over raw headline volume."""
from datetime import date

from platform_app.apps.worlddata.models.evidence import Evidence
from platform_app.apps.worlddata.models.forecast import Forecast
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.research_question import ResearchQuestion
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.extensions import db

OVERVIEW_DOMAINS = (
    ("macro", "Macroeconomics and monetary policy", ("rates", "macro")),
    ("markets", "Global financial markets", ("crypto", "markets")),
    ("energy", "Energy and natural resources", ("oil_energy", "energy")),
    ("agriculture", "Agriculture and food systems", ("agriculture",)),
    ("shipping", "Supply chains and shipping", ("shipping",)),
    ("technology", "Technology and artificial intelligence", ("technology", "ai")),
    ("industry", "Industrial production", ("industry", "industrial")),
    ("demographics", "Demographics", ("demographics",)),
    ("geopolitics", "Geopolitical developments", ("geopolitics",)),
    ("climate", "Climate and environmental systems", ("climate",)),
    ("infrastructure", "Infrastructure", ("infrastructure",)),
    ("trade", "International trade and currencies", ("fx", "trade")),
)


def build_dashboard(*, today: date | None = None) -> dict:
    today = today or date.today()
    theses = db.session.execute(Thesis.scoped().order_by(Thesis.title)).scalars().all()
    by_domain = {}
    for thesis in theses:
        by_domain.setdefault(thesis.domain or "", []).append(thesis)
    coverage = []
    for key, label, aliases in OVERVIEW_DOMAINS:
        matched = []
        for alias in aliases:
            matched.extend(by_domain.get(alias, []))
        coverage.append({
            "key": key, "label": label, "count": len(matched),
            "theses": matched[:5],
        })
    due = [t for t in theses if t.next_review_at is not None and t.next_review_at <= today]
    pending = db.session.execute(
        Evidence.scoped().where(Evidence.review_status == "pending")
        .order_by(Evidence.id.desc()).limit(20)
    ).scalars().all()
    questions = db.session.execute(
        ResearchQuestion.scoped().where(ResearchQuestion.status == "open")
        .order_by(ResearchQuestion.id.desc()).limit(20)
    ).scalars().all()
    news = db.session.execute(
        NewsItem.scoped().order_by(
            NewsItem.published_at.is_(None), NewsItem.published_at.desc(), NewsItem.id.desc()
        ).limit(8)
    ).scalars().all()
    forecasts = db.session.execute(
        Forecast.scoped().where(Forecast.outcome == "pending")
        .order_by(Forecast.horizon_end).limit(10)
    ).scalars().all()
    return {
        "coverage": coverage,
        "due_reviews": due,
        "pending_evidence": pending,
        "open_questions": questions,
        "recent_news": news,
        "open_forecasts": forecasts,
        "thesis_count": len(theses),
    }
