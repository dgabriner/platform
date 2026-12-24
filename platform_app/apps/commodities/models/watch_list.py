"""Named commodity watchlists inside one workspace."""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class WatchList(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_watch_lists"
    __table_args__ = (db.UniqueConstraint("workspace_id", "name", name="uq_cmd_watch_lists_workspace_id_name"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    items = db.relationship("WatchListItem", back_populates="watch_list", cascade="all, delete-orphan")

    @validates("name")
    def _name(self, _key, value):
        value = (value or "").strip()
        if not value or len(value) > 80:
            raise ValueError("watchlist name is required")
        return value

    def __str__(self):
        return self.name


class WatchListItem(WorkspaceScoped, db.Model):
    __tablename__ = "cmd_watch_list_items"
    __table_args__ = (
        db.UniqueConstraint("watch_list_id", "commodity_id", name="uq_cmd_watch_list_items_list_commodity"),
    )

    id = db.Column(db.Integer, primary_key=True)
    watch_list_id = db.Column(db.Integer, db.ForeignKey("cmd_watch_lists.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    commodity_id = db.Column(db.Integer, db.ForeignKey("cmd_commodities.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    watch_list = db.relationship("WatchList", back_populates="items")
    commodity = db.relationship("Commodity")
