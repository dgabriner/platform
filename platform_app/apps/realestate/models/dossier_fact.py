"""One dossier field for a property, with a fact kind. Missing rows mean unknown."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class DossierFact(WorkspaceScoped, db.Model):
    __tablename__ = "re_dossier_facts"
    __table_args__ = (
        db.UniqueConstraint("property_id", "field_key", name="uq_re_dossier_facts_property_field"),
    )

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    field_key = db.Column(db.String(40), nullable=False)
    value_text = db.Column(db.String(500), nullable=True)
    fact_kind = db.Column(db.String(20), nullable=False, default="unknown")
    source = db.Column(db.String(200), nullable=True)
    as_of = db.Column(db.Date, nullable=True)
    notes = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    property = db.relationship("Property", passive_deletes=True)
