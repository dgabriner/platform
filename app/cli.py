"""Custom `flask` CLI commands."""
import click
from flask import current_app
from flask.cli import with_appcontext

from app.extensions import db


def register_cli(app):
    app.cli.add_command(seed)
    app.cli.add_command(create_user)


@click.command("seed")
@with_appcontext
def seed():
    """Ensure the seed greeting exists and create the dev owner account (non-production only)."""
    from app.models import Counter, Greeting, User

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
    from app.models import User

    email = email.strip().lower()
    if db.session.execute(db.select(User).filter_by(email=email)).scalar():
        raise click.ClickException(f"{email} already exists")
    u = User(email=email, name=name or email.split("@")[0], role=role)
    u.set_password(password)
    db.session.add(u)
    db.session.commit()
    click.echo(f"Created {role} {email}")
