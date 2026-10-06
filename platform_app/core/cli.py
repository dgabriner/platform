"""Custom `flask` CLI commands."""
import click
from flask import current_app
from flask.cli import with_appcontext

from platform_app.core.extensions import db


def register_cli(app):
    app.cli.add_command(seed)
    app.cli.add_command(create_user)
    app.cli.add_command(jobs_cli)
    app.cli.add_command(worker)
    from platform_app.core.generator import new_feature
    app.cli.add_command(new_feature)


@click.command("seed")
@with_appcontext
def seed():
    """Ensure the seed greeting exists and create the dev owner account (non-production only)."""
    from platform_app.core.models import Counter, Greeting, User

    if not db.session.execute(db.select(Greeting).limit(1)).scalar():
        db.session.add(Greeting(name="World", message="Hello, world!"))
    if db.session.get(Counter, "visits") is None:
        db.session.add(Counter(key="visits", value=0))
    email = current_app.config["DEV_OWNER_EMAIL"]
    pw = current_app.config.get("DEV_OWNER_PASSWORD")
    if current_app.config["ENV_NAME"] == "production" or not pw:
        click.echo("Skipping dev owner (production or DEV_OWNER_PASSWORD unset). "
                   "Use `flask create-user EMAIL --role owner`.")
    elif not db.session.execute(db.select(User).filter_by(email=email)).scalar():
        u = User(email=email, name="Dev Owner", role="owner")
        u.set_password(pw)
        db.session.add(u)
        click.echo(f"Created dev owner {email} / {pw}")
    else:
        click.echo(f"Dev owner {email} already exists")
    db.session.commit()


@click.command("create-user")
@click.argument("email")
@click.option("--role", type=click.Choice(["owner", "staff", "driver"]), default="driver")
@click.option("--name", default="")
@click.password_option()
@with_appcontext
def create_user(email, role, name, password):
    """Create a user (prompts for a password)."""
    from platform_app.core.models import User

    email = email.strip().lower()
    if db.session.execute(db.select(User).filter_by(email=email)).scalar():
        raise click.ClickException(f"{email} already exists")
    u = User(email=email, name=name or email.split("@")[0], role=role)
    u.set_password(password)
    db.session.add(u)
    db.session.commit()
    click.echo(f"Created {role} {email}")


@click.group("jobs")
def jobs_cli():
    """Background job queue commands."""


@jobs_cli.command("list")
@click.option("--status", default=None)
@click.option("--limit", default=20)
@with_appcontext
def jobs_list(status, limit):
    """Show recent jobs."""
    from platform_app.core.models import Job
    stmt = db.select(Job).order_by(Job.id.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status == status)
    for j in db.session.execute(stmt).scalars():
        click.echo(f"#{j.id:<5} {j.name:<18} {j.status:<8} attempts={j.attempts} result={j.result} error={j.error or ''}")


@jobs_cli.command("enqueue")
@click.argument("name")
@click.option("--payload", default="{}", help="JSON kwargs for the task")
@with_appcontext
def jobs_enqueue(name, payload):
    """Enqueue a job by name, e.g. `flask jobs enqueue nightly_digest`."""
    import json
    from platform_app.core.jobs import TASKS, enqueue
    if name not in TASKS:
        raise click.ClickException(f"Unknown job. Registered: {', '.join(sorted(TASKS))}")
    j = enqueue(name, **json.loads(payload))
    click.echo(f"Enqueued #{j.id} {name}")


@jobs_cli.command("run")
@with_appcontext
def jobs_run():
    """Run all due jobs once in this process and exit."""
    from platform_app.core.jobs import run_pending
    click.echo(f"Ran {run_pending()} job(s)")


@jobs_cli.command("tasks")
def jobs_tasks():
    """List registered task names."""
    from platform_app.core.jobs import TASKS
    for name, fn in sorted(TASKS.items()):
        click.echo(f"{name:<18} {(fn.__doc__ or '').strip().splitlines()[0] if fn.__doc__ else ''}")


@click.command("worker")
@with_appcontext
def worker():
    """Run the job worker + nightly scheduler in the foreground (separate process)."""
    from platform_app.core.jobs import build_scheduler
    sched = build_scheduler(current_app._get_current_object(), blocking=True)
    click.echo(f"Worker polling every {current_app.config['JOB_POLL_SECONDS']}s; "
               f"nightly digest at {current_app.config['NIGHTLY_HOUR']:02d}:00 {current_app.config['DISPLAY_TZ']}")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass
