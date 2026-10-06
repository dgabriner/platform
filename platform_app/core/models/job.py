from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

JOB_STATUSES = ("queued", "running", "done", "failed")


class Job(db.Model):
    """DB-backed job queue row (used instead of Redis/RQ). See platform_app/core/jobs."""
    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    status = db.Column(db.String(20), nullable=False, default="queued", index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    max_attempts = db.Column(db.Integer, nullable=False, default=3)
    dedupe_key = db.Column(db.String(200), nullable=True, unique=True)
    result = db.Column(db.JSON, nullable=True)
    error = db.Column(db.Text, nullable=True)
    run_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<Job {self.id} {self.name} {self.status}>"
