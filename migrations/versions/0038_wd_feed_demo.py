"""worlddata: wd_feeds.is_demo marker, backfilled; fixture items removed from real feed rows

Revision ID: 0038_wd_feed_demo
Revises: 0037_opp_opportunities
Create Date: 2026-11-08 13:30:00

Adds wd_feeds.is_demo (default false). Exact frozen demo names win over URL overlap. Real names stay real; URL overlap alone
is not demo evidence. Renamed browser demos require exact fixture items, not URL alone. Then it
deletes news items that came from the offline RSS fixtures (exact fixture links on the
example.test host, frozen below) from rows that are NOT demo rows. Demo rows keep their items.
Running the upgrade on an already upgraded database is a no-op (Alembic records the head).
Downgrade drops the column; deleted fixture items are not restored (they were never real).
"""
from alembic import op
import sqlalchemy as sa

revision = "0038_wd_feed_demo"
down_revision = "0037_opp_opportunities"
branch_labels = None
depends_on = None

DEMO_FEED_NAMES = (
    "Techmeme (demo fixture)",
    "EIA Today in Energy (demo fixture)",
    "EIA Today in Energy page (browser fixture)",
)
# <link> of every <item> in apps/worlddata/fixtures/rss/{techmeme,eia_today_in_energy}.xml
FIXTURE_ITEM_LINKS = (
    "https://example.test/techmeme/oil-inventories",
    "https://example.test/techmeme/diesel-cracks",
    "https://example.test/eia/pet-status",
    "https://example.test/eia/diesel-update",
    "https://example.test/eia/brent-wti",
)


def upgrade():
    with op.batch_alter_table("wd_feeds", schema=None) as batch_op:
        batch_op.add_column(sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))
    feeds = sa.table("wd_feeds", sa.column("id", sa.Integer), sa.column("name", sa.String),
                     sa.column("url", sa.String), sa.column("kind", sa.String),
                     sa.column("is_demo", sa.Boolean))
    items = sa.table("wd_news_items", sa.column("feed_id", sa.Integer), sa.column("url", sa.String))
    # Exact demo names are provenance; overlapping RSS URLs alone are not.
    real_names = ("EIA Today in Energy", "Techmeme")
    page = "https://www.eia.gov/todayinenergy/"
    has_fixture = sa.exists(sa.select(1).where(items.c.feed_id == feeds.c.id, items.c.url == page))
    has_other = sa.exists(sa.select(1).where(
        items.c.feed_id == feeds.c.id, sa.or_(items.c.url != page, items.c.url.is_(None))))
    op.execute(feeds.update().where(
        feeds.c.name.not_in(real_names),
        sa.or_(feeds.c.name.in_(DEMO_FEED_NAMES), sa.and_(
            feeds.c.url == page, feeds.c.kind == "browser_page", has_fixture, ~has_other)),
    ).values(is_demo=True))
    real_ids = sa.select(feeds.c.id).where(feeds.c.is_demo.is_(False))
    op.execute(items.delete().where(items.c.url.in_(FIXTURE_ITEM_LINKS), items.c.feed_id.in_(real_ids)))


def downgrade():
    with op.batch_alter_table("wd_feeds", schema=None) as batch_op:
        batch_op.drop_column("is_demo")
