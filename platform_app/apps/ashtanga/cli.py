"""`flask ashtanga ...` commands (blueprint CLI group; present while the app is enabled).

    flask ashtanga check             validate the packaged seed and its illustrations, write nothing
    flask ashtanga load              load the seed; rows that exist are left alone (safe to repeat)
    flask ashtanga load --refresh    also rewrite existing rows that are still marked draft
    flask ashtanga stats             row counts and how many rows are draft, in review and reviewed
    flask ashtanga fetch-photos      download the listed pose photos into the photo folder (live network)

`load` also loads the pose details and the photo list (extras.py) after the main seed.
"""
import click
from sqlalchemy.exc import SQLAlchemyError

from platform_app.apps.ashtanga import content, extras
from platform_app.apps.ashtanga.models import (
    AshAsset, AshPose, AshPoseDetail, AshPosePhoto, AshPosition, AshSection, AshSeries,
)
from platform_app.apps.ashtanga.views import bp
from platform_app.core.extensions import db

bp.cli.short_help = "Ashtanga: load and check the reference content."


@bp.cli.command("check")
def check_cmd():
    """Validate the packaged seed (references, order, illustrations). Writes nothing."""
    data = content.read_seed()
    problems = content.validate_seed(data) + extras.check_files({p.get("id") for p in data.get("poses") or []})
    if problems:
        for problem in problems:
            click.echo(f"PROBLEM {problem}")
        raise click.ClickException(f"{len(problems)} problem(s) found.")
    click.echo("ok: " + ", ".join(f"{len(data[k])} {k}" for k in ("series", "sections", "poses", "assets", "positions"))
               + f", {len(extras.read_json(extras.DETAILS_PATH)['poses'])} pose details"
               + f", {len(extras.read_json(extras.PHOTOS_PATH)['photos'])} photos")


@bp.cli.command("load")
@click.option("--refresh", is_flag=True, help="Also rewrite existing rows that are still draft.")
def load_cmd(refresh):
    """Load the packaged draft content into the database. Safe to run again."""
    try:
        counts = content.load_seed(refresh=refresh)
        counts.update(extras.load_extras(refresh=refresh))
        db.session.commit()
    except content.SeedError as exc:
        db.session.rollback()
        raise click.ClickException(str(exc))
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise click.ClickException(
            f"Nothing was written: the database refused the load ({type(exc).__name__}). A refresh that moves a "
            "step into a slot another step holds cannot be applied row by row; fix the order in the admin first.")
    for name, c in counts.items():
        click.echo(f"{name}: " + " ".join(f"{k}={v}" for k, v in c.items()))


@bp.cli.command("stats")
def stats_cmd():
    """Row counts per table, and review status counts for poses."""
    for model in (AshSeries, AshSection, AshAsset, AshPose, AshPosition, AshPoseDetail, AshPosePhoto):
        click.echo(f"{model.__tablename__}: {db.session.scalar(db.select(db.func.count(model.id)))}")
    for status, n in db.session.execute(
            db.select(AshPose.review_status, db.func.count(AshPose.id)).group_by(AshPose.review_status)):
        click.echo(f"poses {status}: {n}")
    stored = db.session.scalar(db.select(db.func.count(AshPosePhoto.id)).where(AshPosePhoto.file_name.is_not(None)))
    with_photo = db.session.scalar(db.select(db.func.count(db.distinct(AshPosePhoto.pose_id)))
                                   .where(AshPosePhoto.file_name.is_not(None)))
    click.echo(f"photos stored: {stored}, poses with a photo: {with_photo}")


@bp.cli.command("fetch-photos")
@click.option("--allow-network", is_flag=True, help="Allow this live download even when CONNECTOR_ALLOW_NETWORK is off.")
@click.option("--force", is_flag=True, help="Download again even when a stored copy exists.")
@click.option("--pose", "pose_slug", default=None, help="Only this pose slug.")
@click.option("--pause", default=1.0, type=click.FloatRange(0, 60),
              help="Seconds to wait between downloads (raise it if the host answers HTTP 429).")
def fetch_photos_cmd(allow_network, force, pose_slug, pause):
    """Download the listed, freely licensed pose photos into ASHTANGA_PHOTO_DIR (outside git).
    Safe to repeat: a photo already stored is skipped. Run `flask ashtanga load` first."""
    from flask import current_app
    if not (allow_network or current_app.config.get("CONNECTOR_ALLOW_NETWORK")):
        raise click.ClickException("This downloads from Wikimedia Commons and other photo hosts. Pass --allow-network "
                                   "(or set CONNECTOR_ALLOW_NETWORK=1) to allow it.")
    if pose_slug and not extras.slug_ok(pose_slug):
        raise click.ClickException("--pose must be a pose slug such as utthita-trikonasana.")

    def progress(photo, counts):
        state = "ok" if photo.file_name else f"FAILED {photo.fetch_error}"
        click.echo(f"{photo.pose.slug} #{photo.rank}: {state}")

    counts = extras.fetch_photos(force=force, pose_slug=pose_slug, pause=pause, on_progress=progress)
    click.echo(f"folder: {extras.photo_dir()}")
    click.echo(" ".join(f"{k}={v}" for k, v in counts.items()))
    if counts.get("failed"):
        click.echo("Some downloads failed. Run the command again later: stored photos are skipped.")
