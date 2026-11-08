"""Configured news feed (RSS now; browser_page later in W1.6)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

FEED_KINDS = ("rss", "browser_page")


class Feed(WorkspaceScoped, db.Model):
    __tablename__ = "wd_feeds"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="rss")  # rss | browser_page
    url = db.Column(db.String(1000), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    # Demo seed rows read only their offline fixture and never fetch; real rows never read a
    # fixture. Set by the demo seed and backfilled by migration 0038, never chosen by URL.
    is_demo = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    poll_minutes = db.Column(db.Integer, nullable=False, default=60)
    last_fetched_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<Feed {self.id} {self.kind}>"
