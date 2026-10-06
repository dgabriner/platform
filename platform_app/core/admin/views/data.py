"""Time-series admin (owner-only, like the rest of /admin): series, observations, schedules,
ingest runs and a connector status page (which keys are set, never their values)."""
from flask import flash
from flask_admin import BaseView, expose
from flask_admin.actions import action
from wtforms import SelectField, validators

from platform_app.core.admin import OwnerModelView, _deny, _owner_only
from platform_app.core.extensions import db
from platform_app.core.models import IngestRun, Observation, Series, SeriesSchedule


def _connector_choices():
    from platform_app.core.connectors import enabled_connectors
    return [(n, n) for n in enabled_connectors()]


def _every(v, c, m, p):
    from platform_app.core.data.schedules import format_interval
    return format_interval(m.interval_seconds)


class SeriesAdmin(OwnerModelView):
    can_edit = False   # metadata comes from the source; add, refresh or delete
    column_list = ("id", "source", "external_id", "title", "units", "frequency", "last_fetched", "created_at")
    column_details_list = ("id", "source", "external_id", "title", "units", "frequency", "meta", "last_fetched",
                           "created_at", "updated_at", "schedule")
    column_labels = {"meta": "Metadata"}
    column_searchable_list = ("external_id", "title")
    column_filters = ("source", "frequency", "last_fetched")
    column_default_sort = ("id", False)
    form_columns = ("source", "external_id")
    form_overrides = {"source": SelectField}
    form_args = {"source": {"choices": _connector_choices, "label": "Connector"},
                 "external_id": {"label": "Id at the source (e.g. DGS10)",
                                 "validators": [validators.DataRequired(), validators.Length(max=200)]}}

    def on_model_change(self, form, model, is_created):
        from platform_app.core.connectors import enabled_connectors
        model.source = (model.source or "").strip().lower()
        model.external_id = (model.external_id or "").strip()
        if model.source not in enabled_connectors():
            raise validators.ValidationError("Unknown connector.")
        with db.session.no_autoflush:
            dup = db.session.execute(db.select(Series).filter_by(source=model.source,
                                                                  external_id=model.external_id)).scalar()
        if dup is not None and dup is not model:
            raise validators.ValidationError(f"{model.source}:{model.external_id} already exists.")
        if not model.title:
            model.title = model.external_id
        if model.meta is None:
            model.meta = {}

    def after_model_change(self, form, model, is_created):
        if is_created:
            from platform_app.core.jobs import enqueue
            enqueue("refresh_series", series_id=model.id, trigger="admin")
            flash(f"Queued the first refresh of {model.key}. Add a schedule under Series schedules.", "info")

    def delete_model(self, model):
        from platform_app.core.data import delete_series
        try:
            n = delete_series(model)
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            flash(f"Could not delete {model.key}: {exc}", "error")
            return False
        flash(f"Deleted {model.key} and {n} observation(s).", "success")
        return True

    @action("refresh", "Refresh now", "Queue a refresh of the selected series?")
    def action_refresh(self, ids):
        from platform_app.core.jobs import enqueue
        for i in ids:
            enqueue("refresh_series", series_id=int(i), trigger="admin")
        flash(f"Queued {len(ids)} refresh job(s); the worker runs them.", "success")


class ObservationAdmin(OwnerModelView):
    can_create = False
    can_edit = False
    can_delete = False
    column_list = ("series", "date", "value", "updated_at", "fetched_at")
    column_filters = ("series_id", "date", "value")
    column_default_sort = ("date", True)
    page_size = 50


class SeriesScheduleAdmin(OwnerModelView):
    column_list = ("series", "every", "enabled", "next_run_at", "last_enqueued_at")
    column_formatters = {"every": _every}
    column_filters = ("enabled", "next_run_at")
    form_columns = ("series", "interval_seconds", "enabled", "next_run_at")
    form_args = {"series": {"validators": [validators.DataRequired()]},
                 "interval_seconds": {"label": "Every (seconds; 3600 = 1h, 86400 = 1d)",
                                      "validators": [validators.DataRequired(), validators.NumberRange(min=60)]}}
    column_default_sort = ("next_run_at", False)

    def on_model_change(self, form, model, is_created):
        with db.session.no_autoflush:
            other = db.session.execute(db.select(SeriesSchedule).filter_by(series_id=model.series.id)).scalar()
        if other is not None and other is not model:
            raise validators.ValidationError("That series already has a schedule.")
        if model.next_run_at is None:
            from platform_app.core.utils import utcnow
            model.next_run_at = utcnow()


class IngestRunAdmin(OwnerModelView):
    can_create = False
    can_edit = False
    can_delete = False
    column_list = ("id", "started_at", "series_key", "connector", "trigger", "status", "rows_fetched",
                   "rows_upserted", "http_requests", "duration", "job_id", "error")
    column_formatters = {"duration": lambda v, c, m, p: f"{m.duration_ms} ms" if m.duration_ms is not None else ""}
    column_filters = ("status", "connector", "trigger", "started_at", "series_id")
    column_searchable_list = ("series_key", "error")
    column_default_sort = ("id", True)


class ConnectorStatusView(BaseView):
    extra_css = ["/static/css/admin.css"]

    def is_accessible(self):
        return _owner_only()

    def inaccessible_callback(self, name, **kwargs):
        return _deny()

    @expose("/")
    def index(self):
        from platform_app.core.connectors import enabled_connectors, get_connector
        from platform_app.core.connectors.budget import budget_status
        rows = []
        for name in enabled_connectors():
            conn = get_connector(name)
            st = {**conn.status(), **budget_status(conn)}
            last = db.session.execute(db.select(IngestRun).filter_by(connector=name)
                                      .order_by(IngestRun.id.desc()).limit(1)).scalar()
            last_ok = db.session.execute(db.select(db.func.max(IngestRun.finished_at))
                                         .where(IngestRun.connector == name, IngestRun.status == "ok")).scalar()
            n = db.session.execute(db.select(db.func.count(Series.id)).filter_by(source=name)).scalar()
            rows.append({**st, "series": n, "last": last, "last_ok": last_ok})
        return self.render("admin/connector_status.html", rows=rows)


def register(admin):
    cat = "Data"
    admin.add_view(ConnectorStatusView(name="Connectors", endpoint="admin_connectors", category=cat))
    admin.add_view(SeriesAdmin(Series, db.session, name="Series", endpoint="admin_series", category=cat))
    admin.add_view(SeriesScheduleAdmin(SeriesSchedule, db.session, name="Series schedules",
                                       endpoint="admin_series_schedules", category=cat))
    admin.add_view(ObservationAdmin(Observation, db.session, name="Observations", endpoint="admin_observations",
                                    category=cat))
    admin.add_view(IngestRunAdmin(IngestRun, db.session, name="Ingest runs", endpoint="admin_ingest_runs",
                                  category=cat))
