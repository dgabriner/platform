"""Configurable ranking weights for one workspace. Missing criteria stay out of the total."""
from sqlalchemy.orm import validates

from platform_app.apps.opportunities.rules import check_score
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

WEIGHT_FIELDS = (
    "economic_benefit", "eligibility", "strategic_relevance", "complexity",
    "deadline_urgency", "matching_funds", "probability", "time_to_benefit",
    "ongoing_obligations", "capacity",
)


class ScoreWeight(WorkspaceScoped, db.Model):
    __tablename__ = "opp_score_weights"
    __table_args__ = (
        db.UniqueConstraint("workspace_id", name="uq_opp_score_weights_workspace"),
    )

    id = db.Column(db.Integer, primary_key=True)
    economic_benefit = db.Column(db.Float, nullable=False, default=1.0)
    eligibility = db.Column(db.Float, nullable=False, default=1.2)
    strategic_relevance = db.Column(db.Float, nullable=False, default=1.0)
    complexity = db.Column(db.Float, nullable=False, default=0.8)
    deadline_urgency = db.Column(db.Float, nullable=False, default=1.0)
    matching_funds = db.Column(db.Float, nullable=False, default=0.8)
    probability = db.Column(db.Float, nullable=False, default=1.0)
    time_to_benefit = db.Column(db.Float, nullable=False, default=0.7)
    ongoing_obligations = db.Column(db.Float, nullable=False, default=0.6)
    capacity = db.Column(db.Float, nullable=False, default=0.7)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates(*WEIGHT_FIELDS)
    def _weight(self, key, value):
        number = check_score(value if value is not None else 1.0, key, maximum=5)
        return 0.0 if number is None else number

    def as_dict(self):
        return {name: getattr(self, name) for name in WEIGHT_FIELDS}

    def __repr__(self):
        return f"<ScoreWeight {self.workspace_id}>"
