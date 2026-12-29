"""`flask ashtanga ...` commands (blueprint CLI group; present while the app is enabled).

    flask ashtanga check             validate the packaged seed and its illustrations, write nothing
    flask ashtanga load              load the seed; rows that exist are left alone (safe to repeat)
    flask ashtanga load --refresh    also rewrite existing rows that are still marked draft
    flask ashtanga stats             row counts and how many rows are draft, in review and reviewed
"""
import click
from sqlalchemy.exc import SQLAlchemyError

from platform_app.apps.ashtanga import content
from platform_app.apps.ashtanga.models import AshAsset, AshPose, AshPosition, AshSection, AshSeries
from platform_app.apps.ashtanga.views import bp
from platform_app.core.extensions import db

bp.cli.short_help = "Ashtanga: load and check the reference content."


@bp.cli.command("check")
def check_cmd():
    """Validate the packaged seed (references, order, illustrations). Writes nothing."""
    data = content.read_seed()
    problems = content.validate_seed(data)
    if problems:
        for problem in problems:
            click.echo(f"PROBLEM {problem}")
        raise click.ClickException(f"{len(problems)} problem(s) found.")
    click.echo("ok: " + ", ".join(f"{len(data[k])} {k}" for k in ("series", "sections", "poses", "assets", "positions")))


@bp.cli.command("load")
@click.option("--refresh", is_flag=True, help="Also rewrite existing rows that are still draft.")
def load_cmd(refresh):
    """Load the packaged draft content into the database. Safe to run again."""
    try:
        counts = content.load_seed(refresh=refresh)
        db.session.commit()
    except content.SeedError as exc:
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
    for model in (AshSeries, AshSection, AshAsset, AshPose, AshPosition):
        click.echo(f"{model.__tablename__}: {db.session.scalar(db.select(db.func.count(model.id)))}")
    for status, n in db.session.execute(
            db.select(AshPose.review_status, db.func.count(AshPose.id)).group_by(AshPose.review_status)):
        click.echo(f"poses {status}: {n}")
