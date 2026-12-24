"""/brokerage/ home. Signed out: the sign-in page. Signed in without a brokerage membership: a
short explanation (200, so the site root never errors). Members: a phone-sized dashboard."""
from flask import redirect, render_template, url_for
from flask_login import current_user, logout_user

from platform_app.apps.brokerage import access, queries
from platform_app.apps.brokerage.models.listing import Listing, Share
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db


@bp.get("/")
def home():
    if not current_user.is_authenticated:
        return redirect(url_for("brokerage.login"))
    member = access.current_member()
    if member is None:
        return render_template("brokerage/not_member.html")
    if not member.is_active_member:
        logout_user()
        return redirect(url_for("brokerage.login"))
    recent = db.session.execute(
        access.scoped(Listing).filter_by(status="active").order_by(Listing.created_at.desc(), Listing.id.desc())
        .limit(5)).scalars().all()
    mine = db.session.execute(
        db.select(db.func.count()).select_from(Listing)
        .where(Listing.workspace_id == member.workspace_id, Listing.owner_id == member.id,
               Listing.status.in_(("active", "paused", "under_contract")))).scalar()
    shared_new = db.session.execute(
        db.select(db.func.count()).select_from(Share)
        .where(Share.workspace_id == member.workspace_id, Share.to_member_id == member.id,
               Share.seen_at.is_(None))).scalar()
    return render_template("brokerage/home.html", member=member, recent=recent, my_count=mine,
                           shared_new=shared_new, unread=queries.unread_room_count(member))
