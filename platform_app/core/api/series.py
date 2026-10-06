"""/api/v1/series, /api/v1/connectors, /api/v1/ingest-runs: the shared time-series data.

Series are platform-wide (not workspace-scoped). Reading needs the viewer role (token scope
series:read); adding series, changing schedules and starting refreshes are platform-owner only
(owner of the default workspace; token scope series:write, which only the platform owner's own
tokens can hold). Writes never call the source inside the request: they enqueue a
refresh_series job and the worker fetches metadata and observations.
"""
from datetime import date

from flask_smorest import Blueprint, abort
from marshmallow import Schema, ValidationError, fields, validate, validates

from platform_app.core.api import BEARER
from platform_app.core.auth.decorators import requires_platform_owner, requires_role, requires_scope
from platform_app.core.extensions import db
from platform_app.core.models.series import INGEST_STATUSES

blp = Blueprint("series_api", __name__, url_prefix="/api/v1",
                description="Time series shared by all apps (read: viewer + series:read; "
                            "write: platform owner + series:write)")


def _interval_text(sched):
    from platform_app.core.data.schedules import format_interval
    return format_interval(sched.interval_seconds) if sched else None


class ScheduleSchema(Schema):
    every = fields.Function(lambda s: _interval_text(s), metadata={"description": "e.g. 6h, 1d"})
    interval_seconds = fields.Integer()
    enabled = fields.Boolean()
    next_run_at = fields.DateTime()
    last_enqueued_at = fields.DateTime(allow_none=True)


class SeriesSchema(Schema):
    id = fields.Integer()
    source = fields.String()
    external_id = fields.String()
    key = fields.String(metadata={"description": "source:external_id"})
    title = fields.String()
    units = fields.String()
    frequency = fields.String()
    metadata = fields.Dict(attribute="meta")
    last_fetched = fields.DateTime(allow_none=True)
    created_at = fields.DateTime()
    schedule = fields.Nested(ScheduleSchema, allow_none=True)


def _stats(s):
    from platform_app.core.models import Observation
    n, first, last = db.session.execute(
        db.select(db.func.count(Observation.id), db.func.min(Observation.date), db.func.max(Observation.date))
        .where(Observation.series_id == s.id)).one()
    return {"count": n, "first_date": first.isoformat() if first else None,
            "latest_date": last.isoformat() if last else None}


class SeriesDetailSchema(SeriesSchema):
    observations = fields.Function(_stats, metadata={"description": "count, first_date, latest_date"})


class SeriesCreateSchema(Schema):
    source = fields.String(required=True, validate=validate.Length(min=1, max=40),
                           metadata={"description": "Connector name, e.g. fred"})
    external_id = fields.String(required=True, validate=validate.Length(min=1, max=200),
                                metadata={"description": "Id at the source, e.g. DGS10"})
    refresh_every = fields.String(load_default="1d", allow_none=True,
                                  metadata={"description": "Schedule (30m, 6h, 1d, 1w); null = manual only"})
    refresh_now = fields.Boolean(load_default=True, metadata={"description": "Enqueue a first refresh"})

    @validates("refresh_every")
    def _check_every(self, value, **_):
        if value is not None:
            from platform_app.core.data.schedules import parse_interval
            try:
                parse_interval(value)
            except ValueError as exc:
                raise ValidationError(str(exc)) from None


class SeriesCreatedSchema(SeriesDetailSchema):
    note = fields.String(allow_none=True)
    job_id = fields.Integer(allow_none=True, metadata={"description": "The queued refresh_series job"})


class SeriesQuerySchema(Schema):
    source = fields.String()
    q = fields.String(metadata={"description": "Search external id and title"})
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=500))
    offset = fields.Integer(load_default=0, validate=validate.Range(min=0))


class ObservationSchema(Schema):
    date = fields.Date()
    value = fields.Float()
    fetched_at = fields.DateTime(allow_none=True, metadata={
        "description": "UTC time a connector last fetched this value (only with fetched_at=true; null: "
                       "written by hand or before P2.7)"})


class ObservationQuerySchema(Schema):
    start = fields.Date(metadata={"description": "First date (inclusive)"})
    end = fields.Date(metadata={"description": "Last date (inclusive)"})
    limit = fields.Integer(load_default=1000, validate=validate.Range(min=1, max=20000),
                           metadata={"description": "At most this many, the most recent in the range"})
    order = fields.String(load_default="asc", validate=validate.OneOf(["asc", "desc"]))
    fetched_at = fields.Boolean(load_default=False, metadata={"description": "Include each value's fetched_at"})


class ObservationsSchema(Schema):
    series_id = fields.Integer()
    key = fields.String()
    units = fields.String()
    count = fields.Integer()
    observations = fields.List(fields.Nested(ObservationSchema))


class ScheduleUpdateSchema(Schema):
    every = fields.String(metadata={"description": "30m, 6h, 1d, 1w"})
    enabled = fields.Boolean()


class RefreshRequestSchema(Schema):
    full = fields.Boolean(load_default=False, metadata={"description": "Re-fetch metadata and all history"})


class JobQueuedSchema(Schema):
    job_id = fields.Integer()
    status = fields.String()


class ConnectorSchema(Schema):
    name = fields.String()
    title = fields.String()
    description = fields.String()
    configured = fields.Boolean()
    message = fields.String()
    env_key = fields.String(allow_none=True, metadata={"description": "Variable that holds the key (never the key)"})
    rate_limit = fields.String(allow_none=True)
    daily_budget = fields.Integer(allow_none=True, metadata={"description": "Requests per UTC day (null: no cap)"})
    used_today = fields.Integer(metadata={"description": "Requests made today (UTC), all processes"})
    remaining_today = fields.Integer(allow_none=True)


class IngestRunSchema(Schema):
    id = fields.Integer()
    connector = fields.String()
    series_id = fields.Integer(allow_none=True)
    series_key = fields.String()
    trigger = fields.String()
    job_id = fields.Integer(allow_none=True)
    status = fields.String()
    since = fields.Date(allow_none=True)
    rows_fetched = fields.Integer()
    rows_upserted = fields.Integer()
    http_requests = fields.Integer()
    error = fields.String(allow_none=True)
    started_at = fields.DateTime()
    finished_at = fields.DateTime(allow_none=True)
    duration_ms = fields.Integer(allow_none=True)


class IngestRunQuerySchema(Schema):
    series_id = fields.Integer()
    status = fields.String(validate=validate.OneOf(list(INGEST_STATUSES)))
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=500))


def _series_or_404(series_id):
    from platform_app.core.models import Series
    s = db.session.get(Series, series_id)
    if s is None:
        abort(404, message=f"Series {series_id} not found")
    return s


def _enqueue_refresh(s, full=False):
    from platform_app.core.jobs import enqueue
    return enqueue("refresh_series", series_id=s.id, trigger="api", full=full)


@blp.get("/series")
@blp.doc(security=BEARER)
@blp.arguments(SeriesQuerySchema, location="query")
@blp.response(200, SeriesSchema(many=True))
@requires_role("viewer")
@requires_scope("series:read")
def list_series(args):
    """List series (filter by source, search by id or title)."""
    from platform_app.core.models import Series
    stmt = db.select(Series).order_by(Series.source, Series.external_id)
    if args.get("source"):
        stmt = stmt.where(Series.source == args["source"])
    if args.get("q"):
        like = f"%{args['q'].strip()}%"
        stmt = stmt.where(db.or_(Series.external_id.ilike(like), Series.title.ilike(like)))
    return db.session.execute(stmt.limit(args["limit"]).offset(args["offset"])).scalars().all()


@blp.post("/series")
@blp.doc(security=BEARER)
@blp.arguments(SeriesCreateSchema)
@blp.response(201, SeriesCreatedSchema)
@requires_platform_owner
@requires_scope("series:write")
def create_series(data):
    """Add a series, set its schedule and enqueue its first refresh (platform owner)."""
    from platform_app.core.data.refresh import DataError, add_series
    from platform_app.core.data.schedules import set_schedule
    from platform_app.core.models import Series
    source = data["source"].strip().lower()
    if db.session.execute(db.select(Series).filter_by(source=source, external_id=data["external_id"].strip())
                          ).scalar() is not None:
        abort(409, message=f"Series {source}:{data['external_id'].strip()} already exists")
    try:
        s, _, _ = add_series(source, data["external_id"], fetch_metadata=False)
    except KeyError as exc:
        abort(422, errors={"json": {"source": [str(exc).strip("'\"")]}})
    except DataError as exc:
        abort(422, errors={"json": {"external_id": [str(exc)]}})
    if data.get("refresh_every"):
        set_schedule(s, data["refresh_every"])
    from platform_app.core.connectors import get_connector
    conn = get_connector(s.source)
    s.note = None if conn.is_configured() else conn.not_configured_message()
    s.job_id = _enqueue_refresh(s).id if data["refresh_now"] else None
    return s


@blp.get("/series/<int:series_id>")
@blp.doc(security=BEARER)
@blp.response(200, SeriesDetailSchema)
@requires_role("viewer")
@requires_scope("series:read")
def get_series(series_id):
    """One series with its schedule and observation summary."""
    return _series_or_404(series_id)


@blp.get("/series/<int:series_id>/observations")
@blp.doc(security=BEARER)
@blp.arguments(ObservationQuerySchema, location="query")
@blp.response(200, ObservationsSchema)
@requires_role("viewer")
@requires_scope("series:read")
def get_observations(args, series_id):
    """Observations between start and end (inclusive): the most recent `limit`, sorted by `order`."""
    from platform_app.core.models import Observation
    s = _series_or_404(series_id)
    start, end = args.get("start"), args.get("end")
    if start and end and start > end:
        abort(422, errors={"query": {"start": ["start must be on or before end"]}})
    stmt = db.select(Observation.date, Observation.value, Observation.fetched_at).where(Observation.series_id == s.id)
    if start:
        stmt = stmt.where(Observation.date >= start)
    if end:
        stmt = stmt.where(Observation.date <= end)
    rows = db.session.execute(stmt.order_by(Observation.date.desc()).limit(args["limit"])).all()
    if args["order"] == "asc":
        rows.reverse()
    obs = [{"date": d if isinstance(d, date) else date.fromisoformat(str(d)), "value": v} for d, v, _ in rows]
    if args["fetched_at"]:
        for o, row in zip(obs, rows):
            o["fetched_at"] = row[2]
    return {"series_id": s.id, "key": s.key, "units": s.units, "count": len(obs), "observations": obs}


@blp.post("/series/<int:series_id>/refresh")
@blp.doc(security=BEARER)
@blp.arguments(RefreshRequestSchema, required=False)
@blp.response(202, JobQueuedSchema)
@requires_platform_owner
@requires_scope("series:write")
def refresh(data, series_id):
    """Enqueue a refresh_series job now (platform owner)."""
    s = _series_or_404(series_id)
    j = _enqueue_refresh(s, full=bool((data or {}).get("full")))
    return {"job_id": j.id, "status": j.status}


@blp.route("/series/<int:series_id>/schedule", methods=["PUT", "PATCH"])
@blp.doc(security=BEARER)
@blp.arguments(ScheduleUpdateSchema)
@blp.response(200, ScheduleSchema)
@requires_platform_owner
@requires_scope("series:write")
def update_schedule(data, series_id):
    """Create or change the refresh schedule (platform owner)."""
    from platform_app.core.data.schedules import set_schedule
    s = _series_or_404(series_id)
    every = data.get("every") or (s.schedule.interval_seconds if s.schedule else None)
    if every is None:
        abort(422, errors={"json": {"every": ["required when the series has no schedule"]}})
    try:
        return set_schedule(s, every, enabled=data.get("enabled", s.schedule.enabled if s.schedule else True))
    except ValueError as exc:
        abort(422, errors={"json": {"every": [str(exc)]}})


@blp.delete("/series/<int:series_id>/schedule")
@blp.doc(security=BEARER)
@blp.response(204)
@requires_platform_owner
@requires_scope("series:write")
def delete_schedule(series_id):
    """Remove the schedule (manual refresh only) (platform owner)."""
    s = _series_or_404(series_id)
    if s.schedule is not None:
        db.session.delete(s.schedule)
        db.session.commit()


@blp.get("/connectors")
@blp.doc(security=BEARER)
@blp.response(200, ConnectorSchema(many=True))
@requires_role("viewer")
@requires_scope("series:read")
def list_connectors():
    """Connectors and whether each is configured (keys are never returned)."""
    from platform_app.core.connectors import enabled_connectors, get_connector
    from platform_app.core.connectors.budget import budget_status
    return [{**c.status(), **budget_status(c)} for c in map(get_connector, enabled_connectors())]


@blp.get("/ingest-runs")
@blp.doc(security=BEARER)
@blp.arguments(IngestRunQuerySchema, location="query")
@blp.response(200, IngestRunSchema(many=True))
@requires_role("viewer")
@requires_scope("series:read")
def list_ingest_runs(args):
    """Recent refresh attempts, newest first."""
    from platform_app.core.models import IngestRun
    stmt = db.select(IngestRun).order_by(IngestRun.id.desc()).limit(args["limit"])
    if args.get("series_id"):
        stmt = stmt.where(IngestRun.series_id == args["series_id"])
    if args.get("status"):
        stmt = stmt.where(IngestRun.status == args["status"])
    return db.session.execute(stmt).scalars().all()
