"""Idempotent observation writes that behave the same on SQLite and Postgres."""
import logging
from datetime import date as date_type
from datetime import datetime

from sqlalchemy.dialects import postgresql, sqlite

from platform_app.core.extensions import db
from platform_app.core.numbers import NotFiniteError, parse_finite
from platform_app.core.utils import utcnow

log = logging.getLogger("platform.data")

CHUNK = 500  # rows per INSERT; keeps SQLite under its bound-parameter limit


def _as_date(d) -> date_type:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date_type):
        return d
    return date_type.fromisoformat(str(d)[:10])


def normalize_points(points) -> list[dict]:
    """[(date, value)] or [{"date", "value"}] -> sorted dicts, last value wins per date,
    rows whose value is None dropped."""
    by_date = {}
    for p in points:
        d, v = (p["date"], p["value"]) if isinstance(p, dict) else (p[0], p[1])
        if v is None:
            continue
        try:
            number = parse_finite(v, field="value")
        except NotFiniteError as err:
            if err.kind != "nonfinite":
                raise
            log.warning("observations: skipped non-finite value")
            continue
        by_date[_as_date(d)] = number
    return [{"date": d, "value": v} for d, v in sorted(by_date.items())]


def upsert_observations(series_id: int, points, *, commit: bool = True, fetched_at: datetime | None = None) -> int:
    """Insert or update observations of one series, keyed on (series_id, date).

    Re-running with the same data changes no value (only rows whose value differs are
    updated), so the return value is the number of rows inserted or changed.

    fetched_at: when a connector fetched these points (UTC). Every row in `points` is stamped
    with it, unchanged values included (the source confirmed them at that time). Without it
    (hand-written data, seeds) inserted and changed rows get fetched_at NULL, since their value
    no longer comes from a fetch.
    """
    from platform_app.core.models import Observation

    rows = normalize_points(points)
    if not rows:
        return 0
    now = utcnow()
    for r in rows:
        r["series_id"] = series_id
        r["updated_at"] = now
        r["fetched_at"] = fetched_at
    dialect = db.engine.dialect.name
    table = Observation.__table__
    if dialect in ("postgresql", "sqlite"):
        insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
        changed = 0
        for i in range(0, len(rows), CHUNK):
            stmt = insert(table).values(rows[i:i + CHUNK])
            stmt = stmt.on_conflict_do_update(
                index_elements=[table.c.series_id, table.c.date],
                set_={"value": stmt.excluded.value, "updated_at": stmt.excluded.updated_at,
                      "fetched_at": stmt.excluded.fetched_at},
                where=table.c.value.is_distinct_from(stmt.excluded.value),
            )
            # RETURNING lists only rows actually inserted or updated (rowcount is not reliable
            # for multi-row INSERT ... ON CONFLICT on every driver)
            changed += len(db.session.execute(stmt.returning(table.c.id)).all())
    else:  # portable fallback for other engines: read, then insert or update
        existing = {o.date: o for o in db.session.execute(
            db.select(Observation).where(Observation.series_id == series_id,
                                         Observation.date.in_([r["date"] for r in rows]))).scalars()}
        changed = 0
        for r in rows:
            o = existing.get(r["date"])
            if o is None:
                db.session.add(Observation(**r))
                changed += 1
            elif o.value != r["value"]:
                o.value, o.updated_at, o.fetched_at = r["value"], now, fetched_at
                changed += 1
    if fetched_at is not None:   # unchanged values were confirmed by this fetch too
        dates = [r["date"] for r in rows]
        for i in range(0, len(dates), CHUNK):
            db.session.execute(
                db.update(Observation)
                .where(Observation.series_id == series_id, Observation.date.in_(dates[i:i + CHUNK]),
                       db.or_(Observation.fetched_at.is_(None), Observation.fetched_at < fetched_at))
                .values(fetched_at=fetched_at)
                .execution_options(synchronize_session=False))
    if commit:
        db.session.commit()
    return changed


def latest_date(series_id: int):
    from platform_app.core.models import Observation
    return db.session.execute(
        db.select(db.func.max(Observation.date)).where(Observation.series_id == series_id)).scalar()


def delete_series(series, *, commit: bool = True) -> int:
    """Delete a series with its observations and schedule; returns observations removed.
    Bulk delete instead of ORM cascade so a long history is never loaded into memory."""
    from platform_app.core.models import IngestRun, Observation
    n = db.session.execute(db.delete(Observation).where(Observation.series_id == series.id)).rowcount
    db.session.execute(db.update(IngestRun).where(IngestRun.series_id == series.id).values(series_id=None))
    db.session.delete(series)
    if commit:
        db.session.commit()
    return n
