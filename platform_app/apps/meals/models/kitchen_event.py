"""Event meals (meal_kitchen_events, meal_event_dishes) scheduled around a serve time."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.meals.models.recipe import Recipe


class KitchenEvent(WorkspaceScoped, db.Model):
    __tablename__ = "meal_kitchen_events"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    serve_at = db.Column(db.DateTime, nullable=False)
    people = db.Column(db.Integer, nullable=False, default=4)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    dishes = db.relationship("EventDish", back_populates="event", cascade="all, delete-orphan",
                             passive_deletes=True, order_by="EventDish.id")

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<KitchenEvent {self.id}>"


class EventDish(WorkspaceScoped, db.Model):
    __tablename__ = "meal_event_dishes"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("meal_kitchen_events.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    event = db.relationship(KitchenEvent, back_populates="dishes")
    recipe_id = db.Column(db.Integer, db.ForeignKey("meal_recipes.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    recipe = db.relationship(Recipe)
    servings = db.Column(db.Integer, nullable=True)
    serve_offset_minutes = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return f"{self.recipe} for {self.event}"

    def __repr__(self):
        return f"<EventDish {self.id}>"
