"""Demo app: the original greetings feature (home page, visit counter, CRUD API) plus the
generated `products` resource. Use it as the reference for building new apps."""
from flask import render_template

from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="demo",
    title="Demo",
    description="The original greetings feature (home page, visit counter, API) + generated products.",
    nav=[NavItem("Greetings", "demo.home")],
    home_endpoint="demo.home",
    order=100,
)


def seed():
    """Called by `flask seed`: ensure the classic first greeting + visit counter exist."""
    from platform_app.apps.demo.models import Greeting
    from platform_app.core.extensions import db
    from platform_app.core.models import Counter

    if not db.session.execute(db.select(Greeting).limit(1)).scalar():
        db.session.add(Greeting(name="World", message="Hello, world!"))
    if db.session.get(Counter, "visits") is None:
        db.session.add(Counter(key="visits", value=0))


def dashboard_panel(user):
    """HTML card shown on the signed-in user's dashboard."""
    from platform_app.apps.demo.models import Greeting
    from platform_app.core.extensions import db

    mine = db.session.execute(db.select(Greeting).filter_by(author_id=user.id)
                              .order_by(Greeting.id.desc())).scalars().all()
    return render_template("demo/_dashboard_panel.html", mine=mine)


def home_summary(user):
    """Card for /home. Imported lazily so package load does not pull the card module."""
    from platform_app.apps.demo.home_card import build_home_card
    return build_home_card(user)
