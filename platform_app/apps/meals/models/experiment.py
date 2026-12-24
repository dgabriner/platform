"""Culinary experiments (meal_experiments, meal_experiment_runs)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe

STATUSES = ("open", "successful", "abandoned")


class Experiment(WorkspaceScoped, db.Model):
    __tablename__ = "meal_experiments"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="SET NULL"),
                          nullable=True, index=True)
    recipe = db.relationship(Recipe, foreign_keys=[recipe_id])
    title = db.Column(db.String(200), nullable=False)
    hypothesis = db.Column(db.Text, nullable=True)
    variables = db.Column(db.String(300), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="open")
    promoted_recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="SET NULL"),
                                   nullable=True)
    promoted_recipe = db.relationship(Recipe, foreign_keys=[promoted_recipe_id])
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    runs = db.relationship("ExperimentRun", back_populates="experiment", cascade="all, delete-orphan",
                           passive_deletes=True, order_by="ExperimentRun.id")

    def __str__(self):
        return self.title

    def __repr__(self):
        return f"<Experiment {self.id}>"


class ExperimentRun(WorkspaceScoped, db.Model):
    __tablename__ = "meal_experiment_runs"

    id = db.Column(db.Integer, primary_key=True)
    experiment_id = db.Column(db.Integer, db.ForeignKey("meal_experiments.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    experiment = db.relationship(Experiment, back_populates="runs")
    label = db.Column(db.String(120), nullable=False)
    hydration = db.Column(db.Float, nullable=True)
    flour_blend = db.Column(db.String(200), nullable=True)
    temperature_c = db.Column(db.Float, nullable=True)
    ferment_hours = db.Column(db.Float, nullable=True)
    ratio_note = db.Column(db.String(200), nullable=True)
    observation = db.Column(db.Text, nullable=True)
    rating = db.Column(db.Integer, nullable=True)
    formula_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return self.label

    def __repr__(self):
        return f"<ExperimentRun {self.id}>"
