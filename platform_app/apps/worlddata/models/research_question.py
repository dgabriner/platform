"""Research question, hypothesis, competing explanation, or gap under a thesis."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow
from platform_app.apps.worlddata.models.thesis import Thesis

QUESTION_KINDS = ("question", "hypothesis", "alternative", "gap")
QUESTION_STATUSES = ("open", "answered", "parked")


class ResearchQuestion(WorkspaceScoped, db.Model):
    __tablename__ = "wd_research_questions"

    id = db.Column(db.Integer, primary_key=True)
    thesis_id = db.Column(db.Integer, db.ForeignKey("wd_theses.id", ondelete="CASCADE"),
                          nullable=True, index=True)
    thesis = db.relationship(Thesis, backref=db.backref("research_questions"))
    text = db.Column(db.Text, nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="question")
    status = db.Column(db.String(40), nullable=False, default="open")
    competing_with_id = db.Column(
        db.Integer, db.ForeignKey("wd_research_questions.id", ondelete="SET NULL"),
        nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    def __repr__(self):
        return f"<ResearchQuestion {self.id} {self.kind}>"
