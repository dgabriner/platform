"""Recipe history (meal_recipe_versions): a snapshot taken before a formula change."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe


class RecipeVersion(WorkspaceScoped, db.Model):
    __tablename__ = "meal_recipe_versions"
    __table_args__ = (db.UniqueConstraint("recipe_id", "version",
                                          name="uq_meal_recipe_versions_recipe_id_version"),)

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe, backref=db.backref(
        "versions", cascade="all, delete-orphan", passive_deletes=True,
        order_by="RecipeVersion.version"))
    version = db.Column(db.Integer, nullable=False)
    snapshot = db.Column(db.Text, nullable=False)
    note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"v{self.version} {self.recipe}"

    def __repr__(self):
        return f"<RecipeVersion {self.recipe_id} v{self.version}>"
