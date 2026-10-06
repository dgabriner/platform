from flask import flash
from flask_admin.actions import action

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.core.models import Job
from platform_app.core.utils import utcnow


class JobAdmin(OwnerModelView):
    can_create = False
    can_edit = False
    column_list = ("id", "name", "status", "attempts", "run_at", "started_at", "finished_at", "error")
    column_searchable_list = ("name", "error")
    column_filters = ("name", "status", "created_at", "finished_at")
    column_default_sort = ("id", True)

    @action("requeue", "Re-queue", "Re-queue the selected jobs now?")
    def action_requeue(self, ids):
        n = 0
        for j in db.session.execute(db.select(Job).where(Job.id.in_(ids))).scalars():
            j.status, j.run_at, j.attempts, j.error = "queued", utcnow(), 0, None
            n += 1
        db.session.commit()
        flash(f"Re-queued {n} job(s).", "success")


def register(admin):
    admin.add_view(JobAdmin(Job, db.session, name="Jobs", endpoint="admin_jobs"))
