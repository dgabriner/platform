"""One news item from a feed; fingerprint dedupes within a workspace."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.feed import Feed


class NewsItem(WorkspaceScoped, db.Model):
    __tablename__ = "wd_news_items"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", "fingerprint", name="uq_wd_news_items_workspace_fingerprint"),
    )

    id = db.Column(db.Integer, primary_key=True)
    feed_id = db.Column(db.Integer, db.ForeignKey("wd_feeds.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    feed = db.relationship(Feed, backref=db.backref("news_items", cascade="all, delete-orphan"))
    title = db.Column(db.String(500), nullable=False)
    url = db.Column(db.String(1000), nullable=True)
    summary = db.Column(db.Text, nullable=True)
    published_at = db.Column(db.DateTime, nullable=True)
    fetched_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    fingerprint = db.Column(db.String(64), nullable=False)
    raw_archive_id = db.Column(db.Integer, nullable=True)  # reserved; unused until archive ids exist
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __str__(self):
        return self.title

    def __repr__(self):
        return f"<NewsItem {self.id}>"
