"""Watchlists: named lists of series that belong to one workspace (P3.0).

Series are platform-wide data; a watchlist only points at them, so a workspace can follow any
series without owning it. Both tables are workspace-scoped: query them through
`Watchlist.scoped()` / `WatchlistItem.scoped()` and fetch single rows with `get_scoped_or_404`.
"""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Watchlist(WorkspaceScoped, db.Model):
    __tablename__ = "watchlists"
    __table_args__ = (db.UniqueConstraint("workspace_id", "name"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    items = db.relationship("WatchlistItem", back_populates="watchlist", cascade="all, delete-orphan",
                            passive_deletes=True, order_by="WatchlistItem.id")

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<Watchlist {self.id} {self.name!r} ws={self.workspace_id}>"


class WatchlistItem(WorkspaceScoped, db.Model):
    __tablename__ = "watchlist_items"
    __table_args__ = (db.UniqueConstraint("watchlist_id", "series_id"),)

    id = db.Column(db.Integer, primary_key=True)
    watchlist_id = db.Column(db.Integer, db.ForeignKey("watchlists.id", ondelete="CASCADE"), nullable=False,
                             index=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True)
    note = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    watchlist = db.relationship("Watchlist", back_populates="items")
    series = db.relationship("Series")

    def __repr__(self):
        return f"<WatchlistItem {self.id} list={self.watchlist_id} series={self.series_id}>"
