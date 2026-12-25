"""Post, edit and change the status of listings (sellers, brokers, managers).

    /brokerage/sell                 my listings (every status) with how many deal rooms each has
    /brokerage/sell/new             post a deal
    /brokerage/sell/<ref>/edit      edit a deal (owner or manager; anyone else gets 404)
    POST /brokerage/sell/<ref>/status   change the status (owner or manager; anyone else 404)

The form is parsed by listing_form.parse; new listings start "active" with a random public ref.
"""
from flask import abort, flash, redirect, render_template, request, url_for

from platform_app.apps.brokerage import access, listing_form, queries, samples
from platform_app.apps.brokerage.access import role_required
from platform_app.apps.brokerage.constants import LISTING_STATUSES, label
from platform_app.apps.brokerage.models.listing import Listing
from platform_app.apps.brokerage.models.room import Room
from platform_app.apps.brokerage.views import bp
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

FORM = "brokerage/sell/form.html"


def _editable_or_404(member, ref) -> Listing:
    """The listing if `member` may change it; 404 otherwise (no hint that it exists)."""
    listing = queries.listing_by_ref_or_404(ref)
    if not queries.can_edit_listing(member, listing):
        abort(404)
    return listing


def _render_form(member, text, errors, listing=None, status=200, commit=None):
    owner = listing.owner if listing is not None else member
    return render_template(FORM, listing=listing, values=text, errors=errors, owner_label=owner.public_label,
                           commit=commit or listing_form.commitment_text(listing),
                           firmness_choices=listing_form.FIRMNESS, firm_for=listing_form.FIRM_FOR), status


@bp.get("/sell")
@role_required("seller", "broker")
def my_listings():
    member = access.current_member()
    listings = db.session.execute(
        samples.apply_listing(access.scoped(Listing).where(Listing.owner_id == member.id))
        .order_by(Listing.created_at.desc(), Listing.id.desc())).scalars().all()
    counts = dict(db.session.execute(
        db.select(Room.listing_id, db.func.count(Room.id))
        .join(Listing, Listing.id == Room.listing_id)
        .where(Room.workspace_id == access.workspace_id(), Listing.owner_id == member.id)
        .group_by(Room.listing_id)).all())
    return render_template("brokerage/sell/mine.html", listings=listings, counts=counts)


@bp.route("/sell/new", methods=["GET", "POST"])
@role_required("seller", "broker")
def listing_new():
    member = access.current_member()
    if request.method == "GET":
        return _render_form(member, listing_form.initial(), {})
    values, errors = listing_form.parse(request.form)
    commit, commit_errors = listing_form.parse_commitment(request.form, utcnow())
    errors.update(commit_errors)
    if errors:
        flash("Check the marked fields.", "error")
        return _render_form(member, listing_form.as_text(values), errors, status=400, commit=commit)
    listing = Listing(workspace_id=member.workspace_id, owner_id=member.id, status="active", is_sample=False,
                      ref=access.unique_code(Listing, "ref", lambda: "D-" + access.random_code(5)))
    listing_form.apply(listing, values)
    listing_form.apply_commitment(listing, commit)
    db.session.add(listing)
    db.session.commit()
    flash(f"Your deal {listing.ref} is live. Buyers see it as posted by {member.public_label}.", "success")
    return redirect(url_for("brokerage.deal", ref=listing.ref))


@bp.route("/sell/<ref>/edit", methods=["GET", "POST"])
@role_required("seller", "broker")
def listing_edit(ref):
    member = access.current_member()
    listing = _editable_or_404(member, ref)
    if request.method == "GET":
        return _render_form(member, listing_form.initial(listing), {}, listing=listing)
    values, errors = listing_form.parse(request.form)
    commit, commit_errors = listing_form.parse_commitment(request.form, utcnow(), listing)
    errors.update(commit_errors)
    if errors:
        flash("Check the marked fields.", "error")
        return _render_form(member, listing_form.as_text(values), errors, listing=listing, status=400, commit=commit)
    listing_form.apply(listing, values)
    listing_form.apply_commitment(listing, commit)
    db.session.commit()
    flash(f"Saved {listing.ref}.", "success")
    return redirect(url_for("brokerage.deal", ref=listing.ref))


@bp.post("/sell/<ref>/status")
@role_required("seller", "broker")
def listing_status(ref):
    member = access.current_member()
    listing = _editable_or_404(member, ref)
    status = (request.form.get("status") or "").strip()
    if status not in {v for v, _ in LISTING_STATUSES}:
        flash("Pick a status from the list.", "error")
    elif status == listing.status:
        flash(f"{listing.ref} is already {label(LISTING_STATUSES, status).lower()}.", "success")
    else:
        listing.status = status
        db.session.commit()
        flash(f"{listing.ref} is now {label(LISTING_STATUSES, status).lower()}.", "success")
    return redirect(url_for("brokerage.deal", ref=listing.ref))
