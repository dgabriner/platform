"""Latest news card for the home dashboard."""
from flask import url_for

from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.core.example import looks_like_example
from platform_app.core.extensions import db
from platform_app.core.home_cards import card


def build_home_card(user):
    item = db.session.execute(
        NewsItem.scoped().order_by(NewsItem.id.desc()).limit(1)).scalars().first()
    if item is None:
        return card("worlddata", "World Data", url_for("worlddata.home"), "No news yet",
                    "Feed items show up here after a poll or flask seed.", empty=True)
    feed_name = item.feed.name if item.feed is not None else ""
    example = looks_like_example(item.title, item.summary, feed_name)
    title = (item.title or "").strip()
    metric = title if len(title) <= 80 else title[:77] + "..."
    if example:
        detail = "Example item from a demo feed. Not a live headline."
    else:
        detail = "Latest item in the news inbox."
    return card("worlddata", "World Data", url_for("worlddata.news_inbox"), metric, detail,
                example=example)
