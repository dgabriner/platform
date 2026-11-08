"""`flask data ...`: connectors, series, schedules, refreshes and ingest runs."""
import click
from flask.cli import with_appcontext

from platform_app.core.extensions import db
from platform_app.core.models.series import INGEST_STATUSES


def _series_or_fail(ref):
    from platform_app.core.data.refresh import DataError, find_series
    try:
        s = find_series(ref)
    except DataError as exc:
        raise click.ClickException(str(exc)) from None
    if s is None:
        raise click.ClickException(f"No series {ref!r} (use an id, source:external_id or an external id)")
    return s


def _fmt(dt):
    """Stored UTC -> DISPLAY_TZ, e.g. "2026-10-05 20:57 PDT"."""
    if not dt:
        return "never"
    from flask import current_app

    from platform_app.core.utils import to_local
    loc = to_local(dt, current_app.config["DISPLAY_TZ"])
    return loc.strftime("%Y-%m-%d %H:%M ") + loc.tzname()


@click.group("data")
def data_cli():
    """Time series: connectors, series, schedules, refreshes."""


@data_cli.command("connectors")
@with_appcontext
def connectors_cmd():
    """List connectors and whether each is configured (keys are never shown)."""
    from platform_app.core.connectors import enabled_connectors, get_connector
    from platform_app.core.connectors.budget import used_today
    for name in enabled_connectors():
        st = get_connector(name).status()
        state = "configured" if st["configured"] else "NOT CONFIGURED"
        budget = "no daily cap" if st["daily_budget"] is None else f"budget {used_today(name)}/{st['daily_budget']} today"
        click.echo(f"{name:<12} {state:<15} {budget:<22} {st['title']}")
        if not st["configured"]:
            click.echo(f"{'':<12} {st['message']}")


@data_cli.command("series")
@click.option("--source", default=None)
@with_appcontext
def series_cmd(source):
    """List series with observation counts, latest date and schedule."""
    from platform_app.core.data.schedules import format_interval
    from platform_app.core.models import Observation, Series
    stmt = db.select(Series).order_by(Series.id)
    if source:
        stmt = stmt.filter_by(source=source)
    for s in db.session.execute(stmt).scalars():
        n, last = db.session.execute(db.select(db.func.count(Observation.id), db.func.max(Observation.date))
                                     .where(Observation.series_id == s.id)).one()
        sched = s.schedule
        every = "manual" if sched is None else \
            (f"every {format_interval(sched.interval_seconds)}" + ("" if sched.enabled else " (paused)"))
        click.echo(f"#{s.id:<4} {s.key:<24} obs={n:<6} latest={last or '-'} fetched={_fmt(s.last_fetched)} "
                   f"{every:<16} {s.title[:60]}")


@data_cli.command("add-series")
@click.argument("source")
@click.argument("external_id")
@click.option("--every", default="1d", show_default=True, help="Refresh interval (30m, 6h, 1d, 1w) or 'none'")
@click.option("--no-fetch", is_flag=True, help="Do not fetch metadata now")
@click.option("--refresh", "refresh_now", is_flag=True, help="Also fetch observations now")
@with_appcontext
def add_series_cmd(source, external_id, every, no_fetch, refresh_now):
    """Add a series, e.g. `flask data add-series fred DGS10 --every 1d --refresh`."""
    from platform_app.core.connectors import ConnectorError
    from platform_app.core.data.refresh import DataError, add_series, refresh_series
    from platform_app.core.data.schedules import format_interval, parse_interval, set_schedule
    try:
        seconds = None if every.lower() in ("none", "manual", "") else parse_interval(every)
        s, created, note = add_series(source, external_id, fetch_metadata=not no_fetch)
    except (KeyError, ValueError, DataError, ConnectorError) as exc:
        raise click.ClickException(str(exc).strip("'\"")) from None
    click.echo(f"{'Added' if created else 'Already present:'} series #{s.id} {s.key} {s.title}")
    if note:
        click.echo(f"Note: {note}")
    if seconds:
        set_schedule(s, seconds)
        click.echo(f"Refresh every {format_interval(seconds)} (next run: as soon as the worker polls)")
    if refresh_now:
        _report(refresh_series(s, trigger="cli"))


def _report(run):
    if run.status == "ok":
        click.echo(f"Run #{run.id} ok: {run.series_key} fetched={run.rows_fetched} "
                   f"upserted={run.rows_upserted} requests={run.http_requests} ({run.duration_ms} ms)")
        return True
    if run.status == "computed":
        click.echo(f"Run #{run.id} computed, not fetched: {run.series_key}")
        return True
    label = {"not_configured": "not configured", "budget_exhausted": "budget exhausted"}.get(run.status, "failed")
    click.echo(f"Run #{run.id} {label}: {run.series_key}: {run.error}", err=True)
    return False


@data_cli.command("refresh")
@click.argument("refs", nargs=-1)
@click.option("--all", "all_series", is_flag=True, help="Every series")
@click.option("--due", is_flag=True, help="Enqueue the series whose schedule is due (what the worker does)")
@click.option("--enqueue", is_flag=True, help="Queue refresh_series jobs instead of running here")
@click.option("--full", is_flag=True, help="Re-fetch metadata and the whole history")
@with_appcontext
def refresh_cmd(refs, all_series, due, enqueue, full):
    """Refresh series now: `flask data refresh DGS10`, `--all`, or `--due`."""
    from platform_app.core.data.refresh import refresh_series
    from platform_app.core.models import Series
    if due:
        from platform_app.core.data.schedules import enqueue_due
        jobs = enqueue_due()
        click.echo(f"Enqueued {len(jobs)} due refresh job(s); run them with `flask jobs run` or the worker")
        return
    if all_series:
        targets = db.session.execute(db.select(Series).order_by(Series.id)).scalars().all()
    elif refs:
        targets = [_series_or_fail(r) for r in refs]
    else:
        raise click.UsageError("Name one or more series, or pass --all or --due")
    if enqueue:
        from platform_app.core.jobs import enqueue as enqueue_job
        for s in targets:
            j = enqueue_job("refresh_series", series_id=s.id, trigger="cli", full=full)
            click.echo(f"Enqueued job #{j.id} refresh_series {s.key}")
        return
    ok = True
    for s in targets:
        ok = _report(refresh_series(s, trigger="cli", full=full)) and ok
    if not ok:
        raise SystemExit(1)


@data_cli.command("refresh-sources")
@with_appcontext
def refresh_sources_cmd():
    """Pull the free catalog, and keyed sources when a key is set.

    Idempotent. One source failing does not stop the others. A missing key is a
    skip. Live fetch stays off unless CONNECTOR_ALLOW_NETWORK is true.
    """
    from platform_app.core.data.sources_refresh import refresh_enabled_sources
    report = refresh_enabled_sources()
    for line in report["lines"]:
        click.echo(line)
    if report["failed"]:
        raise SystemExit(1)


@data_cli.command("schedule-catalog")
@click.option("--every", default="1d", show_default=True, help="Interval for new schedules (at least 6h)")
@click.option("--resume", is_flag=True, help="Also turn on paused catalog schedules and feeds")
@click.option("--pause", is_flag=True, help="Turn off catalog schedules and real feeds (creates nothing)")
@with_appcontext
def schedule_catalog_cmd(every, resume, pause):
    """Enable daily schedules for the keyless catalog (and keyed rows whose key is set).

    Idempotent. Never fetches. With CONNECTOR_ALLOW_NETWORK false, new rows start paused.
    """
    from platform_app.core.data.catalog_schedules import schedule_catalog
    try:
        report = schedule_catalog(every, resume=resume, pause=pause)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    for line in report["lines"]:
        click.echo(line)


@data_cli.command("schedule")
@click.argument("ref")
@click.option("--every", default=None, help="New interval (30m, 6h, 1d, 1w)")
@click.option("--pause", is_flag=True)
@click.option("--resume", is_flag=True)
@click.option("--remove", is_flag=True, help="Delete the schedule (manual refresh only)")
@with_appcontext
def schedule_cmd(ref, every, pause, resume, remove):
    """Set, pause, resume or remove a series' refresh schedule."""
    from platform_app.core.data.schedules import format_interval, set_schedule
    s = _series_or_fail(ref)
    if remove:
        if s.schedule is not None:
            db.session.delete(s.schedule)
            db.session.commit()
        click.echo(f"{s.key}: manual refresh only")
        return
    current = s.schedule
    if current is None and not every:
        raise click.ClickException(f"{s.key} has no schedule; pass --every")
    try:
        sched = set_schedule(s, every or current.interval_seconds,
                             enabled=False if pause else True if resume or current is None else current.enabled)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from None
    state = "paused" if not sched.enabled else f"next run {_fmt(sched.next_run_at)}"
    click.echo(f"{s.key}: every {format_interval(sched.interval_seconds)}, {state}")


@data_cli.command("runs")
@click.option("--limit", default=20, show_default=True)
@click.option("--series", "series_ref", default=None)
@click.option("--status", default=None, type=click.Choice(list(INGEST_STATUSES)))
@with_appcontext
def runs_cmd(limit, series_ref, status):
    """Show recent ingest runs (newest first)."""
    from platform_app.core.models import IngestRun
    stmt = db.select(IngestRun).order_by(IngestRun.id.desc()).limit(limit)
    if series_ref:
        stmt = stmt.where(IngestRun.series_id == _series_or_fail(series_ref).id)
    if status:
        stmt = stmt.where(IngestRun.status == status)
    for r in db.session.execute(stmt).scalars():
        click.echo(f"#{r.id:<5} {_fmt(r.started_at)} {r.series_key:<24} {r.trigger:<8} {r.status:<14} "
                   f"fetched={r.rows_fetched} upserted={r.rows_upserted} req={r.http_requests} "
                   f"{r.duration_ms if r.duration_ms is not None else '-'}ms {r.error or ''}")


@data_cli.command("observations")
@click.argument("ref")
@click.option("--limit", default=10, show_default=True)
@with_appcontext
def observations_cmd(ref, limit):
    """Print the latest observations of a series."""
    from platform_app.core.models import Observation
    s = _series_or_fail(ref)
    rows = db.session.execute(db.select(Observation).filter_by(series_id=s.id)
                              .order_by(Observation.date.desc()).limit(limit)).scalars().all()
    click.echo(f"{s.key} {s.title} ({s.units})")
    for o in reversed(rows):
        click.echo(f"{o.date.isoformat()}  {o.value:g}")


@data_cli.command("prune-archive")
@click.option("--max-age-days", type=click.FloatRange(min=0), default=None,
              help="Delete files older than this (default CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS; 0: no age limit).")
@click.option("--max-mb", type=click.FloatRange(min=0), default=None,
              help="Then delete the oldest files until the archive fits (default CONNECTOR_RAW_ARCHIVE_MAX_MB; "
                   "0: no size cap).")
@click.option("--dry-run", is_flag=True, help="Only report what would be deleted.")
@with_appcontext
def prune_archive_cmd(max_age_days, max_mb, dry_run):
    """Apply the raw response archive retention limits (also runs nightly)."""
    from platform_app.core.connectors.archive import prune_archive
    r = prune_archive(max_age_days=max_age_days, max_mb=max_mb, dry_run=dry_run)
    verb = "would delete" if dry_run else "deleted"
    limits = (f"max age {r['max_age_days']:g} days" if r["max_age_days"] else "no age limit") + ", " + \
             (f"max {r['max_mb']:g} MB" if r["max_mb"] else "no size cap")
    click.echo(f"{r['root']}: {verb} {r['deleted_files']} file(s), {r['deleted_bytes']} bytes; "
               f"kept {r['kept_files']} file(s), {r['kept_bytes']} bytes ({limits})")
