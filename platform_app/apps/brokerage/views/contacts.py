"""A broker's contacts, sharing a deal with contacts, and "Shared with me" for everyone.

Contacts are private: every lookup filters on the brokerage workspace and on owner_id, so any
other member (managers included) gets 404. Sharing with a member adds a Share row and an in-app
notification. Sharing with someone who is not a member makes a single-use join invite and an
sms: link the broker sends from their own phone; the site itself never sends anything.

The listing owner and a paused account get the same Share row as any other member, but no
notification, and the owner never sees a share of their own deal under "Shared with me". So the
result ("Sent in the app", then "Already has this deal") and the "Sent before" mark on the share
page read exactly as for any other member, and never tell a broker which contact is the seller.
"""
from __future__ import annotations

import re

from flask import abort, flash, make_response, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from platform_app.apps.brokerage import access, constants, links, queries, samples, services
from platform_app.apps.brokerage.access import member_required, role_required
from platform_app.apps.brokerage.brand import brand
from platform_app.apps.brokerage.models.contact import Contact
from platform_app.apps.brokerage.models.listing import Share
from platform_app.apps.brokerage.models.member import Member
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db

NAME_MAX = 120
COMPANY_MAX = 160
NOTES_MAX = 500
BULK_MAX_LINES = 500
BULK_MAX_CHARS = 100_000
BAD_LINES_SHOWN = 10
LIST_MAX = 500          # contacts shown on one page (search narrows the rest)
SHARED_MAX = 200        # newest "Shared with me" rows read
ID_MAX = 2**31 - 1      # Postgres INTEGER; larger ids from a URL or form would make the driver raise

# Share outcomes: (label, pill kind). There is no outcome for the listing owner or a paused account:
# they read "sent" the first time and "already" after that, exactly like any other member, because
# "they posted it" or "paused" would tell the broker who the anonymous seller is.
OUTCOMES = {
    "sent": ("Sent in the app", "ok"),
    "invite": ("Not a member yet", "warn"),
    "already": ("Already has this deal", "muted"),
    "self": ("That's you", "muted"),
}


# --- helpers -----------------------------------------------------------------------------------
def _own_contacts(member):
    """select(Contact) for `member`'s own contacts in the brokerage workspace."""
    return samples.apply_contact(access.scoped(Contact).where(Contact.owner_id == member.id))


def _by_name(stmt):
    return stmt.order_by(db.func.lower(Contact.name), Contact.id)


def _own_contact_or_404(contact_id, member) -> Contact:
    if not 1 <= contact_id <= ID_MAX:
        abort(404)
    contact = access.get_or_404(Contact, contact_id)
    if contact.owner_id != member.id:
        abort(404)
    samples.reject_contact(contact)
    return contact


def _member_phones(ws_id, phones) -> set[str]:
    """Which of `phones` belong to an active brokerage member, in one query."""
    phones = sorted(set(phones))
    if not phones:
        return set()
    return set(db.session.execute(
        db.select(Member.phone_e164).where(Member.workspace_id == ws_id, Member.status == "active",
                                           Member.phone_e164.in_(phones))).scalars())


def _duplicate(member, phone_e164, exclude_id=None) -> Contact | None:
    stmt = _own_contacts(member).where(Contact.phone_e164 == phone_e164)
    if exclude_id is not None:
        stmt = stmt.where(Contact.id != exclude_id)
    return db.session.execute(stmt.limit(1)).scalar()


def _safe_next(value) -> str | None:
    """A same-site brokerage path to return to after adding a contact, else None."""
    value = (value or "").strip()
    if (value.startswith(url_for("brokerage.home")) and len(value) <= 200 and value.isprintable()
            and "//" not in value and "\\" not in value):
        return value
    return None


def _read_form(form):
    """(values, phone_e164, errors) from the single contact form."""
    values = {k: (form.get(k) or "").strip() for k in ("name", "phone", "company", "notes")}
    errors = {}
    if not values["name"] or len(values["name"]) > NAME_MAX:
        errors["name"] = f"Enter a name (up to {NAME_MAX} characters)."
    phone = access.normalize_phone(values["phone"])
    if phone is None:
        errors["phone"] = "Enter a valid phone number, for example (415) 555-0123."
    if len(values["company"]) > COMPANY_MAX:
        errors["company"] = f"Keep the company under {COMPANY_MAX} characters."
    if len(values["notes"]) > NOTES_MAX:
        errors["notes"] = f"Keep notes under {NOTES_MAX} characters."
    return values, phone, errors


def _dup_error(dup) -> str:
    if dup is not None:
        return f"This number is already saved as {dup.name}."
    return "This number is already in your contacts."


def _plural(n, word) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _render_form(contact=None, values=None, errors=None, status=200, **bulk):
    ctx = dict(contact=contact, values=values or {}, errors=errors or {},
               next=_safe_next(request.values.get("next")), is_member=False, sms_href=access.sms_href,
               bulk_text="", bulk_error="", bad_lines=[], bad_more=0,
               bulk_open=request.args.get("mode") == "bulk")
    if contact is not None:
        ctx["is_member"] = contact.phone_e164 in _member_phones(contact.workspace_id, [contact.phone_e164])
    ctx.update(bulk)
    return render_template("brokerage/contacts/form.html", **ctx), status


# --- contact list --------------------------------------------------------------------------------
@bp.get("/contacts")
@role_required("broker")
def contacts():
    member = access.current_member()
    q = (request.args.get("q") or "").strip()[:80]
    stmt = _own_contacts(member)
    if q:
        conds = [Contact.name.icontains(q, autoescape=True), Contact.company.icontains(q, autoescape=True)]
        digits = re.sub(r"\D", "", q)
        if digits and re.fullmatch(r"[\d\s().+\-]+", q):
            conds.append(Contact.phone_e164.contains(digits, autoescape=True))
        stmt = stmt.where(db.or_(*conds))
    rows = db.session.execute(_by_name(stmt).limit(LIST_MAX + 1)).scalars().all()
    more = len(rows) > LIST_MAX
    rows = rows[:LIST_MAX]
    return render_template("brokerage/contacts/list.html", contacts=rows, q=q, more=more,
                           member_phones=_member_phones(member.workspace_id, [c.phone_e164 for c in rows]),
                           sms_href=access.sms_href)


# --- add one, or paste a list -------------------------------------------------------------------
@bp.route("/contacts/new", methods=["GET", "POST"])
@role_required("broker")
def contact_new():
    member = access.current_member()
    if request.method == "GET":
        return _render_form()
    if request.form.get("mode") == "bulk":
        return _bulk_add(member)
    values, phone, errors = _read_form(request.form)
    if not errors:
        dup = _duplicate(member, phone)
        if dup is not None:
            errors["phone"] = _dup_error(dup)
    if not errors:
        db.session.add(Contact(workspace_id=member.workspace_id, owner_id=member.id, name=values["name"],
                               phone_e164=phone, company=values["company"] or None, notes=values["notes"] or None))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            errors["phone"] = _dup_error(None)
        else:
            flash(f"Added {values['name']}.", "success")
            return redirect(_safe_next(request.form.get("next")) or url_for("brokerage.contacts"))
    return _render_form(values=values, errors=errors, status=400)


def _parse_line(line: str):
    """(name, phone_e164) from "Name, phone", "phone, Name" or tab separated columns, else None."""
    sep = "\t" if "\t" in line else ","
    parts = [p.strip().strip('"').strip() for p in line.split(sep)]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return None
    joiner = ", " if sep == "," else " "
    phone = access.normalize_phone(parts[-1])
    if phone is not None:
        name = joiner.join(parts[:-1])
    else:
        phone = access.normalize_phone(parts[0])
        if phone is None:
            return None
        name = joiner.join(parts[1:])
    if len(name) > NAME_MAX or not any(ch.isalpha() for ch in name):
        return None
    return name, phone


def _bulk_add(member):
    text = request.form.get("lines") or ""
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    error = None
    if len(text) > BULK_MAX_CHARS or len(lines) > BULK_MAX_LINES:
        error = f"Paste up to {BULK_MAX_LINES} lines at a time. Nothing was added."
    elif not lines:
        error = "Paste at least one line with a name and a phone number."
    if error:
        return _render_form(status=400, bulk_text=text[:BULK_MAX_CHARS], bulk_error=error, bulk_open=True)

    taken = set(db.session.execute(_own_contacts(member).with_only_columns(Contact.phone_e164)).scalars())
    new, dupes, bad = [], 0, []
    for line in lines:
        parsed = _parse_line(line)
        if parsed is None:
            bad.append(line)
            continue
        name, phone = parsed
        if phone in taken:
            dupes += 1
            continue
        taken.add(phone)
        new.append(Contact(workspace_id=member.workspace_id, owner_id=member.id, name=name, phone_e164=phone))
    if not new and not dupes:
        return _render_form(status=400, bulk_text=text, bulk_open=True, bad_lines=bad[:BAD_LINES_SHOWN],
                            bad_more=max(0, len(bad) - BAD_LINES_SHOWN),
                            bulk_error="None of these lines could be read. Use one contact per line: name, phone.")
    if new:
        db.session.add_all(new)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return _render_form(status=400, bulk_text=text, bulk_open=True,
                                bulk_error="Some of these numbers were saved at the same moment. Nothing was "
                                           "added. Try again.")
    summary = f"Added {_plural(len(new), 'contact')}." if new else "No new contacts."
    if dupes:
        summary += f" {dupes} already in your list."
    flash(summary, "success")
    if bad:
        shown = "; ".join(ln if len(ln) <= 60 else ln[:57] + "..." for ln in bad[:BAD_LINES_SHOWN])
        more = f" and {len(bad) - BAD_LINES_SHOWN} more" if len(bad) > BAD_LINES_SHOWN else ""
        flash(f"Could not read {_plural(len(bad), 'line')}: {shown}{more}", "error")
    return redirect(url_for("brokerage.contacts"))


# --- edit and delete -----------------------------------------------------------------------------
@bp.route("/contacts/<int:contact_id>/edit", methods=["GET", "POST"])
@role_required("broker")
def contact_edit(contact_id):
    member = access.current_member()
    contact = _own_contact_or_404(contact_id, member)
    if request.method == "GET":
        return _render_form(contact, values={"name": contact.name, "phone": access.format_phone(contact.phone_e164),
                                             "company": contact.company or "", "notes": contact.notes or ""})
    values, phone, errors = _read_form(request.form)
    if not errors:
        dup = _duplicate(member, phone, exclude_id=contact.id)
        if dup is not None:
            errors["phone"] = _dup_error(dup)
    if not errors:
        contact.name, contact.phone_e164 = values["name"], phone
        contact.company, contact.notes = values["company"] or None, values["notes"] or None
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            errors["phone"] = _dup_error(None)
        else:
            flash(f"Saved {values['name']}.", "success")
            return redirect(url_for("brokerage.contacts"))
    return _render_form(contact, values=values, errors=errors, status=400)


@bp.post("/contacts/<int:contact_id>/delete")
@role_required("broker")
def contact_delete(contact_id):
    member = access.current_member()
    contact = _own_contact_or_404(contact_id, member)
    name = contact.name
    # The database sets Share.contact_id to NULL; do it here too (SQLite may not enforce FKs).
    db.session.execute(db.update(Share).where(Share.workspace_id == contact.workspace_id,
                                              Share.contact_id == contact.id).values(contact_id=None))
    db.session.delete(contact)
    db.session.commit()
    flash(f"Deleted {name}. Deals you shared with them stay shared.", "success")
    return redirect(url_for("brokerage.contacts"))


# --- share a deal --------------------------------------------------------------------------------
def _int_ids(raw_values) -> set[int]:
    ids = set()
    for raw in raw_values[:LIST_MAX]:
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            continue
        if 1 <= value <= ID_MAX:
            ids.add(value)
    return ids


def _qty(value) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


def _share_with(member, listing, contacts, note):
    """Share `listing` with each contact; returns one result dict per contact. Caller commits."""
    energy = constants.label(constants.ENERGY_TYPES, listing.energy_type, None)
    region = constants.label(constants.REGIONS, listing.region, None)
    summary = f"{energy} {_qty(listing.quantity)} {listing.quantity_unit} in {region}"
    deal_url = url_for("brokerage.deal", ref=listing.ref)
    first = (member.display_name or "").split()[0] if (member.display_name or "").strip() else "A broker"
    have_it = set(db.session.execute(
        access.scoped(Share).with_only_columns(Share.to_member_id)
        .where(Share.listing_id == listing.id, Share.to_member_id.is_not(None))).scalars())
    results = []
    for contact in contacts:
        row = {"contact": contact, "outcome": None, "url": None, "sms": None}
        target = services.find_member_by_phone(contact.phone_e164)
        if target is not None and target.id == member.id:
            row["outcome"] = "self"
        elif target is not None:
            if target.id in have_it:
                row["outcome"] = "already"
            else:
                # The owner and a paused account get the same row (so "Sent before" and a later
                # "Already has this deal" match any member) but no notification.
                db.session.add(Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=member.id,
                                     contact_id=contact.id, to_member_id=target.id, note=note))
                if target.id != listing.owner_id and target.is_active_member:
                    access.notify(target, f"{member.display_name} shared a deal with you", summary, deal_url)
                have_it.add(target.id)
                row["outcome"] = "sent"
        else:
            invite, token = services.create_invite(
                created_by=member, kind="join", role="buyer", max_uses=1, days=constants.SHARE_INVITE_DAYS,
                listing=listing, label=f"Share {listing.ref}")
            db.session.add(Share(workspace_id=listing.workspace_id, listing_id=listing.id, from_id=member.id,
                                 contact_id=contact.id, invite_id=invite.id, note=note))
            url = links.external_url("brokerage.join", token=token)
            text = f"{first} shared an energy deal with you on {brand().name}: {url}"
            if note:
                text += "\n" + note
            row.update(outcome="invite", url=url, sms=access.sms_href(contact.phone_e164, text))
        results.append(row)
    return results


@bp.route("/deals/<ref>/share", methods=["GET", "POST"])
@role_required("broker")
def share(ref):
    member = access.current_member()
    listing = queries.listing_by_ref_or_404(ref)
    if listing.status != "active":
        abort(404)
    picked, note, errors = set(), "", {}
    if request.method == "POST":
        picked = _int_ids(request.form.getlist("contact_ids"))
        note = (request.form.get("note") or "").strip()
        chosen = db.session.execute(
            _by_name(_own_contacts(member).where(Contact.id.in_(picked)))).scalars().all() if picked else []
        if len(note) > constants.NOTE_MAX:
            errors["note"] = f"Keep the note under {constants.NOTE_MAX} characters."
        elif access.contact_info_in(note):
            errors["note"] = access.CONTACT_INFO_ERROR
        if not chosen:
            errors["contacts"] = "Pick at least one contact."
        if not errors:
            results = _share_with(member, listing, chosen, note or None)
            db.session.commit()
            # The raw invite tokens exist only in this response: no redirect, no caching.
            resp = make_response(render_template("brokerage/contacts/share_done.html", listing=listing,
                                                 results=results, outcomes=OUTCOMES))
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Referrer-Policy"] = "no-referrer"
            return resp
    contacts_ = db.session.execute(_by_name(_own_contacts(member)).limit(LIST_MAX)).scalars().all()
    sent_before = set(db.session.execute(
        access.scoped(Share).with_only_columns(Share.contact_id)
        .where(Share.listing_id == listing.id, Share.from_id == member.id, Share.contact_id.is_not(None))).scalars())
    return render_template(
        "brokerage/contacts/share.html", listing=listing, contacts=contacts_, picked=picked, note=note,
        errors=errors, sent_before=sent_before,
        member_phones=_member_phones(member.workspace_id, [c.phone_e164 for c in contacts_]),
    ), (400 if errors else 200)


# --- shared with me ------------------------------------------------------------------------------
@bp.get("/shared")
@member_required
def shared():
    member = access.current_member()
    rows = db.session.execute(
        access.scoped(Share).where(Share.to_member_id == member.id)
        .options(joinedload(Share.listing), joinedload(Share.sender))
        .order_by(Share.created_at.desc(), Share.id.desc()).limit(SHARED_MAX)).scalars().all()
    # Seen marks are set by the deal page, not here, so "New" stays until the deal is opened. A share
    # of the member's own deal is never delivered (see _share_with), so it never shows here.
    shares = [s for s in rows if s.listing is not None and s.listing.workspace_id == member.workspace_id
              and s.listing.owner_id != member.id and queries.can_view_listing(member, s.listing)]
    return render_template("brokerage/contacts/shared.html", shares=shares)
