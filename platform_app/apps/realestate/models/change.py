"""Change log (C7): one row per tracked change to a property, written by mapper events in the
same transaction as the change (changes.py), on every write path (pages, API, sheet import,
/admin, seed).

Kinds: created, price_drop, price_rise, status (shortlist), listing_status (market), area_match.
Rows with `alert` true (price_drop, status, listing_status, area_match) become inbox
notifications through the `realestate_change_alerts` job, which sets `notified_at` once per row.
The created and price rows double as the property's price history."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

CHANGE_KINDS = ("created", "price_drop", "price_rise", "status", "listing_status", "area_match")
ALERT_KINDS = ("price_drop", "status", "listing_status", "area_match")


class Change(WorkspaceScoped, db.Model):
    __tablename__ = "re_changes"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    old_value = db.Column(db.String(200), nullable=True)
    new_value = db.Column(db.String(200), nullable=True)
    price = db.Column(db.Float, nullable=True)       # price after the change (history)
    watch_area_id = db.Column(db.Integer, db.ForeignKey("re_watch_areas.id", ondelete="SET NULL"),
                              nullable=True, index=True)
    source = db.Column(db.String(20), nullable=False, default="app")
    observed_on = db.Column(db.Date, nullable=False)
    alert = db.Column(db.Boolean, nullable=False, default=False)
    notified_at = db.Column(db.DateTime, nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    property = db.relationship("Property", passive_deletes=True)
    watch_area = db.relationship("WatchArea", passive_deletes=True)

    def __repr__(self):
        return f"<Change {self.id} {self.kind}>"
