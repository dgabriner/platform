"""/brokerage/ home. Signed out: the sign-in page. Signed in without a brokerage membership: a
short explanation (200, so the site root never errors). Members: the market at a glance (KPIs, deals
by energy type, a strip of reference prices), then their own numbers and actions, then the latest
deals, then tiles for the other platform apps (see platform_apps). The full market lives at
/brokerage/market (views/market.py)."""
from flask import redirect, render_template, url_for
from flask_login import current_user, logout_user
from sqlalchemy.orm import joinedload
from werkzeug.routing import BuildError

from platform_app.apps.brokerage import access, queries, samples
from platform_app.apps.brokerage.models.listing import Listing, Share
from platform_app.apps.brokerage.views import bp
from platform_app.apps.brokerage.views import market as mkt
from platform_app.core import registry
from platform_app.core.extensions import db

RECENT_MAX = 5
# Apps that get no tile: the brokerage itself, demo (the developers' reference app), and ashtanga
# (a personal practice companion, not part of the brokerage showcase).
NOT_SHOWCASED = frozenset({"brokerage", "demo", "ashtanga"})


def platform_apps() -> list[dict]:
    """Tiles for the other enabled apps that have a home page, in manifest order. Members open
    them with their brokerage session; there they are viewers of the brokerage workspace, so they
    can look around but not add or change anything."""
    tiles = []
    for m in registry.manifests(registry.enabled_names()):
        if m.name in NOT_SHOWCASED or not m.home_endpoint:
            continue
        try:
            url = url_for(m.home_endpoint)
        except BuildError:
            continue
        tiles.append({"name": m.name, "title": m.title, "description": m.description, "url": url})
    return tiles


def new_shared_count(member) -> int:
    """Shares to `member` not opened yet, counting only deals the member may still open (an active
    listing, or one they are in a room of, or manage) and never a share of their own deal: the same
    rule as the Shared page."""
    rows = db.session.execute(
        access.scoped(Share).where(Share.to_member_id == member.id, Share.seen_at.is_(None))
        .options(joinedload(Share.listing))).scalars().all()
    return sum(1 for s in rows if s.listing is not None and s.listing.workspace_id == member.workspace_id
               and s.listing.owner_id != member.id
               and (s.listing.status == "active" or queries.can_view_listing(member, s.listing)))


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
    ws_id = member.workspace_id
    recent = db.session.execute(
        samples.apply_listing(access.scoped(Listing).filter_by(status="active"))
        .order_by(Listing.created_at.desc(), Listing.id.desc())
        .limit(RECENT_MAX)).scalars().all()
    mine = db.session.execute(
        db.select(db.func.count()).select_from(Listing)
        .where(Listing.workspace_id == ws_id, Listing.owner_id == member.id,
               Listing.status.in_(("active", "paused", "under_contract")))).scalar()
    from platform_app.apps.brokerage.views.negotiate import awaiting_me
    return render_template("brokerage/home.html", member=member, recent=recent, my_count=mine,
                           awaiting=awaiting_me(member),
                           shared_new=new_shared_count(member), unread=queries.unread_room_count(member),
                           kpi=mkt.overview(ws_id), energy=mkt.energy_bars(mkt.active_counts(ws_id)),
                           strip=mkt.reference_strip(mkt.references(ws_id)), apps=platform_apps())
