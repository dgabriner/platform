"""Alert rules, alert events and in-app notifications (P3.0).

* `alert_rules`: one condition on one (global) series, owned by a workspace. Kinds:
  `above` (latest value at or above threshold), `below` (at or below), `pct_up` and
  `pct_down` (latest value changed by at least threshold percent against the value
  `window_days` earlier). `enabled` turns a rule off; `armed` is the evaluator's re-arm
  state (a rule fires once, then waits until its condition clears before it can fire again).
  `managed_by` / `managed_ref` mark rules an app keeps in sync with its own rows (for example
  Commodities Tracker thresholds); those are edited through the app, not the core pages.
* `alert_events`: one row per firing, unique per (rule, observation date), so the same rule
  never fires twice for the same observation.
* `notifications`: in-app inbox rows per user and workspace. Nothing is sent outside the app.
"""
from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

ALERT_KINDS = ("above", "below", "pct_up", "pct_down")
PCT_KINDS = ("pct_up", "pct_down")
KIND_LABELS = {"above": "at or above", "below": "at or below",
               "pct_up": "up by at least", "pct_down": "down by at least"}


class AlertRule(WorkspaceScoped, db.Model):
    __tablename__ = "alert_rules"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, default="")
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    threshold = db.Column(db.Float, nullable=False)
    window_days = db.Column(db.Integer, nullable=True)   # pct_up / pct_down only
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    armed = db.Column(db.Boolean, nullable=False, default=True)
    managed_by = db.Column(db.String(40), nullable=True)
    managed_ref = db.Column(db.String(120), nullable=True, unique=True)
    last_evaluated_at = db.Column(db.DateTime, nullable=True)
    last_fired_at = db.Column(db.DateTime, nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    series = db.relationship("Series")
    events = db.relationship("AlertEvent", back_populates="rule", cascade="all, delete-orphan",
                             passive_deletes=True, lazy="dynamic")

    @validates("kind")
    def _check_kind(self, key, kind):
        if kind not in ALERT_KINDS:
            raise ValueError(f"kind must be one of {', '.join(ALERT_KINDS)}")
        return kind

    @property
    def is_managed(self) -> bool:
        return bool(self.managed_by)

    @property
    def condition_text(self) -> str:
        from platform_app.core.alerts.rules import describe
        return describe(self.kind, self.threshold, self.window_days)

    def __str__(self):
        return self.name or self.condition_text

    def __repr__(self):
        return f"<AlertRule {self.id} {self.kind} {self.threshold} s={self.series_id} ws={self.workspace_id}>"


class AlertEvent(WorkspaceScoped, db.Model):
    __tablename__ = "alert_events"
    __table_args__ = (db.UniqueConstraint("rule_id", "observation_date"),)

    id = db.Column(db.Integer, primary_key=True)
    rule_id = db.Column(db.Integer, db.ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True)
    observation_date = db.Column(db.Date, nullable=False)
    value = db.Column(db.Float, nullable=False)
    base_date = db.Column(db.Date, nullable=True)      # pct rules: the comparison observation
    base_value = db.Column(db.Float, nullable=True)
    change_pct = db.Column(db.Float, nullable=True)
    message = db.Column(db.String(500), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    rule = db.relationship("AlertRule", back_populates="events")
    series = db.relationship("Series")

    def __repr__(self):
        return f"<AlertEvent {self.id} rule={self.rule_id} {self.observation_date}>"


class Notification(WorkspaceScoped, db.Model):
    __tablename__ = "notifications"
    __table_args__ = (db.Index("ix_notifications_inbox", "user_id", "workspace_id", "read_at"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(40), nullable=False, default="alert")
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False, default="")
    url = db.Column(db.String(500), nullable=True)
    alert_event_id = db.Column(db.Integer, db.ForeignKey("alert_events.id", ondelete="CASCADE"), nullable=True,
                               index=True)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    alert_event = db.relationship("AlertEvent")

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    def __repr__(self):
        return f"<Notification {self.id} user={self.user_id} ws={self.workspace_id} read={self.is_read}>"
