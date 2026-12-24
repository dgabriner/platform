"""Named comparison sets and their members (at most 6 properties)."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class CompareSet(WorkspaceScoped, db.Model):
    __tablename__ = "re_compare_sets"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    members = db.relationship("CompareMember", cascade="all, delete-orphan",
                              passive_deletes=True, order_by="CompareMember.position",
                              back_populates="compare_set")


class CompareMember(WorkspaceScoped, db.Model):
    __tablename__ = "re_compare_members"
    __table_args__ = (
        db.UniqueConstraint("set_id", "property_id", name="uq_re_compare_members_set_property"),
    )

    id = db.Column(db.Integer, primary_key=True)
    set_id = db.Column(db.Integer, db.ForeignKey("re_compare_sets.id", ondelete="CASCADE"),
                       nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("re_properties.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    compare_set = db.relationship("CompareSet", passive_deletes=True, back_populates="members")
    property = db.relationship("Property", passive_deletes=True)
