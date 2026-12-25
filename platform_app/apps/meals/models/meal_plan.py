"""C8 week targets (meal_plans): the plan helper's constraints for one week, kept so the week
page can show daily calories against them. One row per week (Monday) and workspace."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class MealPlan(WorkspaceScoped, db.Model):
    __tablename__ = "meal_plans"
    __table_args__ = (db.UniqueConstraint("workspace_id", "week_start", name="uq_meal_plans_workspace_id_week_start"),)

    id = db.Column(db.Integer, primary_key=True)
    week_start = db.Column(db.Date, nullable=False)
    kcal_min = db.Column(db.Float, nullable=True)       # per person per day
    kcal_max = db.Column(db.Float, nullable=True)
    people = db.Column(db.Integer, nullable=False, default=1)
    exclusions = db.Column(db.String(500), nullable=True)   # comma separated words
    meals = db.Column(db.String(100), nullable=True)        # comma separated slots the helper fills
    notes = db.Column(db.Text, nullable=True)
    prep_notes = db.Column(db.Text, nullable=True)
    budget = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def exclusion_list(self) -> list[str]:
        return [w.strip().lower() for w in (self.exclusions or "").split(",") if w.strip()]

    def __str__(self):
        return f"Week of {self.week_start}"

    def __repr__(self):
        return f"<MealPlan {self.id} {self.week_start}>"
