from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class Greeting(WorkspaceScoped, db.Model):
    __tablename__ = "greetings"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Text, nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # backref adds User.greetings from the app side, so core.models.User stays app-agnostic
    author = db.relationship("User", backref=db.backref("greetings", lazy="select"))

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "message": self.message,
            "created_at": self.created_at.isoformat() + "Z" if self.created_at else None,
            "updated_at": self.updated_at.isoformat() + "Z" if self.updated_at else None,
            "author_id": self.author_id,
            "workspace_id": self.workspace_id,
        }

    def __repr__(self):
        return f"<Greeting {self.id} {self.name!r}>"
