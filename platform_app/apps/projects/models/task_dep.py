"""Finish-to-start dependency: task_id cannot finish before depends_on_id."""
from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow


class TaskDep(WorkspaceScoped, db.Model):
    __tablename__ = "pb_task_deps"
    __table_args__ = (db.UniqueConstraint("task_id", "depends_on_id", name="uq_pb_task_deps_pair"),)

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("pb_tasks.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    depends_on_id = db.Column(db.Integer, db.ForeignKey("pb_tasks.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<TaskDep {self.task_id}->{self.depends_on_id}>"
