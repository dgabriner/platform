"""Configurable opportunity source. Demo rows read fixtures. Live fetch stays off by default."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import SOURCE_KINDS, check_choice, check_source_url
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Source(WorkspaceScoped, db.Model):
    __tablename__ = "opp_sources"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="manual")
    url = db.Column(db.String(1000), nullable=True)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    poll_minutes = db.Column(db.Integer, nullable=False, default=1440)
    daily_cap = db.Column(db.Integer, nullable=False, default=10)
    fetches_today = db.Column(db.Integer, nullable=False, default=0)
    fetch_day = db.Column(db.Date, nullable=True)
    last_fetched_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    license_note = db.Column(db.String(400), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates("kind")
    def _kind(self, _key, value):
        return check_choice(value, SOURCE_KINDS, "source kind")

    @validates("url")
    def _url(self, _key, value):
        return check_source_url(value)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<Source {self.id} {self.kind}>"
