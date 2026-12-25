"""Manager Mode: a dashboard, QR invites for events and prospects, and the member list.

Managers run the brokerage, so these pages show real names, phones and companies. Every
route is manager_required (non-managers 403, signed out to /brokerage/login) and every query
is limited to the brokerage workspace, so a member or invite of another workspace is a 404.

Invite links and PIN reset links are secrets: the pages that show them send
Cache-Control: no-store and Referrer-Policy: no-referrer.
"""
import re

from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from platform_app.apps.brokerage import access, links, queries, samples, services
from platform_app.apps.brokerage.access import manager_required
from platform_app.apps.brokerage.brand import brand
from platform_app.apps.brokerage.constants import (
    INVITE_DEFAULT_DAYS,
    INVITE_DEFAULT_USES,
    MEMBER_STATUSES,
    PIN_RESET_HOURS,
    ROLE_VALUES,
    ROLES,
    label,
)
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.member import BrkInvite, Member
from platform_app.apps.brokerage.models.room import Room
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

SECRET_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
MEMBERS_PAGE_SIZE = 50
INVITES_SHOWN = 100
MEMBER_ROWS_SHOWN = 20
CLOSED_STAGES = ("closed", "declined")
ACTIONS = ("disable", "enable", "unlock", "role", "make_manager", "remove_manager", "pin_reset")
QR_LINE = "Scan to join. You will pick a PIN."


def _count(stmt) -> int:
    count = stmt.with_only_columns(db.func.count(), maintain_column_froms=True).order_by(None)
    return int(db.session.execute(count).scalar() or 0)


def _invite_form(values=None) -> dict:
    form = {"role": "", "label": "", "max_uses": str(INVITE_DEFAULT_USES), "days": str(INVITE_DEFAULT_DAYS)}
    form.update(values or {})
    return form


def _active_join_invites():
    return access.scoped(BrkInvite).where(
        BrkInvite.kind == "join", BrkInvite.revoked_at.is_(None), BrkInvite.uses < BrkInvite.max_uses,
        BrkInvite.expires_at > utcnow())


# --- dashboard -------------------------------------------------------------------------------
@bp.get("/manager")
@manager_required
def manager():
    me = access.current_member()
    ws_id = access.workspace_id()
    by_role = dict(db.session.execute(
        samples.apply_member(db.select(Member.role, db.func.count()).where(
            Member.workspace_id == ws_id, Member.status == "active"))
        .group_by(Member.role)).all())
    counts = {
        "roles": [(value, text, int(by_role.get(value, 0))) for value, text in ROLES],
        "members": sum(int(n) for n in by_role.values()),
        "managers": _count(samples.apply_member(
            access.scoped(Member).where(Member.is_manager.is_(True), Member.status == "active"))),
        "listings": _count(samples.apply_listing(access.scoped(Listing).where(Listing.status == "active"))),
        "rooms": _count(samples.apply_rooms(access.scoped(Room).where(Room.stage.notin_(CLOSED_STAGES)))),
        "invites": _count(_active_join_invites()),
    }
    newest = db.session.execute(
        samples.apply_member(access.scoped(Member)).order_by(
            Member.created_at.desc(), Member.id.desc()).limit(5)).scalars().all()
    recent_rooms = db.session.execute(
        samples.apply_rooms(access.scoped(Room)).order_by(
            db.func.coalesce(Room.last_message_at, Room.created_at).desc(), Room.id.desc())
        .limit(5)).scalars().all()
    rooms = [{"room": r, "buyer": queries.label_for(r, r.buyer, me), "seller": queries.label_for(r, r.seller, me)}
             for r in recent_rooms]
    from platform_app.apps.brokerage.views.negotiate import QUEUE_SHOWN, desk_queues
    return render_template("brokerage/manager/dashboard.html", counts=counts, newest=newest, rooms=rooms,
                           form=_invite_form(), queues=desk_queues(me), rows_shown=QUEUE_SHOWN)


# --- invites ---------------------------------------------------------------------------------
@bp.route("/manager/invites", methods=["GET", "POST"])
@manager_required
def invites():
    error = None
    form = _invite_form()
    if request.method == "POST":
        me = access.current_member()
        form = _invite_form({k: (request.form.get(k) or "").strip() for k in ("role", "label", "max_uses", "days")})
        try:
            invite, _token = services.create_invite(created_by=me, kind="join", role=form["role"],
                                                    label=form["label"], max_uses=form["max_uses"],
                                                    days=form["days"])
        except ValueError as exc:
            db.session.rollback()
            error = str(exc)
        else:
            db.session.commit()
            flash("Invite ready. Show this QR code or share the link.", "success")
            return redirect(url_for("brokerage.invite_show", invite_id=invite.id))
    stmt = access.scoped(BrkInvite).where(BrkInvite.kind == "join", BrkInvite.listing_id.is_(None))
    total = _count(stmt)
    rows = db.session.execute(
        stmt.order_by(BrkInvite.created_at.desc(), BrkInvite.id.desc()).limit(INVITES_SHOWN)).scalars().all()
    html = render_template("brokerage/manager/invites.html", invites=rows, total=total, shown=INVITES_SHOWN,
                           form=form, error=error)
    return (html, 400) if error else html


def _join_invite_or_404(invite_id) -> BrkInvite:
    invite = access.get_or_404(BrkInvite, invite_id)
    if invite.kind != "join" or invite.listing_id is not None:
        abort(404)  # a broker's share link belongs to that broker and their contact
    return invite


@bp.get("/manager/invites/<int:invite_id>")
@manager_required
def invite_show(invite_id):
    invite = _join_invite_or_404(invite_id)
    token = services.invite_token(invite)
    url = qr = None
    if token is not None:
        url = links.external_url("brokerage.join", token=token)
        qr = links.qr_svg(url, label=f"Join {brand().name}")
    html = render_template("brokerage/manager/invite_show.html", invite=invite, url=url, qr=qr, qr_line=QR_LINE)
    return html, 200, SECRET_HEADERS


@bp.post("/manager/invites/<int:invite_id>/revoke")
@manager_required
def invite_revoke(invite_id):
    invite = _join_invite_or_404(invite_id)
    if invite.revoked_at is None:
        invite.revoked_at = utcnow()
        db.session.commit()
        flash("Invite revoked. Its QR code and link no longer work.", "success")
    else:
        flash("That invite was already revoked.", "success")
    return redirect(url_for("brokerage.invites"))


# --- members ---------------------------------------------------------------------------------
def _page_arg() -> int:
    try:
        return max(1, min(int(request.args.get("page", "1")), 100000))
    except (TypeError, ValueError):
        return 1


@bp.get("/manager/members")
@manager_required
def members():
    q = (request.args.get("q") or "").strip()[:80]
    role = (request.args.get("role") or "").strip()
    status = (request.args.get("status") or "").strip()
    stmt = samples.apply_member(access.scoped(Member))
    if q:
        terms = [Member.display_name.icontains(q, autoescape=True), Member.handle.icontains(q, autoescape=True),
                 Member.company.icontains(q, autoescape=True)]
        digits = re.sub(r"\D", "", q)
        if len(digits) >= 3:
            terms.append(Member.phone_e164.contains(digits, autoescape=True))
        stmt = stmt.where(or_(*terms))
    if role in ROLE_VALUES:
        stmt = stmt.where(Member.role == role)
    elif role == "manager":
        stmt = stmt.where(Member.is_manager.is_(True))
    else:
        role = ""
    if status in MEMBER_STATUSES:
        stmt = stmt.where(Member.status == status)
    else:
        status = ""
    total = _count(stmt)
    pages = max(1, -(-total // MEMBERS_PAGE_SIZE))
    page = min(_page_arg(), pages)
    rows = db.session.execute(
        stmt.order_by(Member.created_at.desc(), Member.id.desc())
        .offset((page - 1) * MEMBERS_PAGE_SIZE).limit(MEMBERS_PAGE_SIZE)).scalars().all()
    now = utcnow()
    people = [{"m": m, "locked": services.lock_state(m, now) is not None} for m in rows]
    args = {k: v for k, v in (("q", q), ("role", role), ("status", status)) if v}
    return render_template("brokerage/manager/members.html", people=people, q=q, role=role, status=status,
                           total=total, page=page, pages=pages, args=args)


@bp.get("/manager/members/<int:member_id>")
@manager_required
def member_show(member_id):
    target = access.get_or_404(Member, member_id)
    samples.reject_member(target)
    listing_stmt = samples.apply_listing(access.scoped(Listing).where(Listing.owner_id == target.id))
    room_stmt = queries.rooms_for(target)
    listings = db.session.execute(
        listing_stmt.order_by(Listing.created_at.desc(), Listing.id.desc()).limit(MEMBER_ROWS_SHOWN)).scalars().all()
    rooms = db.session.execute(room_stmt.limit(MEMBER_ROWS_SHOWN)).scalars().all()
    return render_template("brokerage/manager/member_show.html", target=target, me=access.current_member(),
                           listings=listings, listing_count=_count(listing_stmt), rooms=rooms,
                           room_count=_count(room_stmt), lock=services.lock_state(target),
                           shown=MEMBER_ROWS_SHOWN)


@bp.post("/manager/members/<int:member_id>/<action>")
@manager_required
def member_action(member_id, action):
    if action not in ACTIONS:
        abort(404)
    target = access.get_or_404(Member, member_id)
    samples.reject_member(target)
    if access.has_core_rights(target.user):
        abort(404)  # an account with rights outside the brokerage is never managed from here
    me = access.current_member()
    back = redirect(url_for("brokerage.member_show", member_id=target.id))
    is_self = target.id == me.id
    name = target.display_name

    if action == "disable":
        if is_self:
            flash("You cannot disable yourself. Ask another manager.", "error")
            return back
        if target.status != "disabled":
            target.status = "disabled"
            # End every session of this person (core stamps auth_rev into the session id).
            target.user.auth_rev = int(target.user.auth_rev or 0) + 1
        flash(f"{name} is disabled and signed out everywhere.", "success")
    elif action == "enable":
        target.status = "active"
        flash(f"{name} is active again.", "success")
    elif action == "unlock":
        services.unlock(target)
        flash(f"{name} can try their PIN again.", "success")
    elif action == "role":
        role = (request.form.get("role") or "").strip()
        if role not in ROLE_VALUES:
            flash("Pick seller, buyer or broker.", "error")
            return back
        target.role = role
        flash(f"{name} is now a {label(ROLES, role, None).lower()}.", "success")
    elif action == "make_manager":
        target.is_manager = True
        flash(f"{name} is now a manager.", "success")
    elif action == "remove_manager":
        if is_self:
            flash("You cannot remove your own manager access. Ask another manager.", "error")
            return back
        target.is_manager = False
        flash(f"{name} is no longer a manager.", "success")
    elif action == "pin_reset":
        if not target.is_active_member:
            flash("Enable this member before making a PIN reset link.", "error")
            return back
        # Only the newest PIN link works: older unused ones for this member stop now.
        db.session.execute(
            db.update(BrkInvite)
            .where(BrkInvite.workspace_id == target.workspace_id, BrkInvite.kind == "pin_reset",
                   BrkInvite.member_id == target.id, BrkInvite.revoked_at.is_(None))
            .values(revoked_at=utcnow())
            .execution_options(synchronize_session=False))
        invite, token = services.create_invite(created_by=me, kind="pin_reset", member=target)
        db.session.commit()
        url = links.external_url("brokerage.pin_reset", token=token)
        sms = access.sms_href(target.phone_e164,
                              f"Use this link to set a new {brand().name} PIN: {url}")
        html = render_template("brokerage/manager/pin_reset_link.html", target=target, invite=invite, url=url,
                               sms=sms, qr=links.qr_svg(url, label=f"Set a new {brand().name} PIN"),
                               hours=PIN_RESET_HOURS)
        return html, 200, SECRET_HEADERS
    db.session.commit()
    return back
