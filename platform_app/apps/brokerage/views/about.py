"""About (/brokerage/about): what is built, what the build cost and how to build what comes next.
Members only. The figures and text live in platform_app/apps/brokerage/about.py."""
from flask import render_template

from platform_app.apps.brokerage import about
from platform_app.apps.brokerage.access import member_required
from platform_app.apps.brokerage.views import bp


@bp.get("/about")
@member_required
def about_page():
    return render_template("brokerage/about.html", a=about)
