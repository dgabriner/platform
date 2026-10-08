"""Time series shared by every app: `series` (what), `observations` (values by date),
`series_schedules` (how often to refresh) and `ingest_runs` (one row per refresh attempt).

Series are platform-wide reference data (a FRED rate is the same for every workspace), so
they are not workspace-scoped; access is controlled by role and the series:read / series:write
token scopes. Write observations with platform_app.core.data.upsert_observations() and
delete a series with platform_app.core.data.delete_series() (SQLite does not enforce the
ON DELETE CASCADE foreign keys, so observations are removed explicitly).
"""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

INGEST_STATUSES = ("running", "ok", "error", "not_configured", "budget_exhausted", "computed")


class Series(db.Model):
    __tablename__ = "series"
    __table_args__ = (db.UniqueConstraint("source", "external_id"),)

    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(40), nullable=False, index=True)        # connector name, e.g. "fred"
    external_id = db.Column(db.String(200), nullable=False)               # id at the source, e.g. "DGS10"
    title = db.Column(db.String(500), nullable=False, default="")
    units = db.Column(db.String(200), nullable=False, default="")
    frequency = db.Column(db.String(60), nullable=False, default="")
    # "metadata" is reserved on declarative models, so the attribute is `meta`
    meta = db.Column("metadata", db.JSON, nullable=False, default=dict)
    last_fetched = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    observations = db.relationship("Observation", back_populates="series", cascade="all, delete-orphan",
                                   passive_deletes=True, lazy="dynamic")
    schedule = db.relationship("SeriesSchedule", back_populates="series", uselist=False,
                               cascade="all, delete-orphan")

    @property
    def key(self) -> str:
        return f"{self.source}:{self.external_id}"

    def __str__(self):
        return f"{self.key} {self.title}".strip()

    def __repr__(self):
        return f"<Series {self.id} {self.key}>"


class Observation(db.Model):
    __tablename__ = "observations"
    __table_args__ = (db.UniqueConstraint("series_id", "date"),)

    id = db.Column(db.Integer, primary_key=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"), nullable=False)
    date = db.Column(db.Date, nullable=False)  # (series_id, date) unique index serves range reads
    value = db.Column(db.Float, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    # When a connector last fetched this value from its source (UTC). None: written by hand
    # (API, seed) or stored before P2.7.
    fetched_at = db.Column(db.DateTime, nullable=True)

    series = db.relationship("Series", back_populates="observations")

    def __repr__(self):
        return f"<Observation s={self.series_id} {self.date} {self.value}>"


class SeriesSchedule(db.Model):
    """Refresh `series` every `interval_seconds`. The scheduler enqueues a refresh_series job
    when next_run_at is due (see platform_app.core.data.schedules)."""
    __tablename__ = "series_schedules"

    id = db.Column(db.Integer, primary_key=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="CASCADE"), nullable=False,
                          unique=True)
    interval_seconds = db.Column(db.Integer, nullable=False, default=86400)
    enabled = db.Column(db.Boolean, nullable=False, default=True)
    next_run_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    last_enqueued_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    series = db.relationship("Series", back_populates="schedule")

    def __repr__(self):
        return f"<SeriesSchedule s={self.series_id} every={self.interval_seconds}s>"


class IngestRun(db.Model):
    """One connector refresh attempt: what ran, how it ended and how many rows it touched."""
    __tablename__ = "ingest_runs"

    id = db.Column(db.Integer, primary_key=True)
    connector = db.Column(db.String(40), nullable=False, index=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="SET NULL"), nullable=True,
                          index=True)
    series_key = db.Column(db.String(250), nullable=False, default="")   # kept if the series is deleted
    trigger = db.Column(db.String(20), nullable=False, default="manual")  # cli, job, schedule, api, admin
    job_id = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="running", index=True)
    since = db.Column(db.Date, nullable=True)
    rows_fetched = db.Column(db.Integer, nullable=False, default=0)
    rows_upserted = db.Column(db.Integer, nullable=False, default=0)   # inserted or changed
    http_requests = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=True)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    series = db.relationship("Series")

    @property
    def duration_ms(self):
        if self.finished_at is None:
            return None
        return int((self.finished_at - self.started_at).total_seconds() * 1000)

    def __repr__(self):
        return f"<IngestRun {self.id} {self.connector} {self.series_key} {self.status}>"
