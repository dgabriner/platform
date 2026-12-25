"""Counterparty (brokerage app) pages: one blueprint (`brokerage`, prefix /brokerage) shared by every
module in this package. The registry imports each module here, so each one just adds routes:

    auth.py      sign in / out, join from an invite (QR), PIN reset link, Me
    home.py      /brokerage/ (also served at "/" through the manifest's site_root flag)
    deals.py     browse and deal detail
    sell.py      post, edit and change the status of listings
    contacts.py  a broker's contacts, sharing a deal, shared with me
    rooms.py     deal rooms: interest, inbox, messages, reveal, stage, documents
    manager.py   Manager Mode: invites with QR codes, members
    setup.py     /brokerage/setup: the platform owner turns on Manager Mode from the browser
    messages.py  Messages: direct texts and deal rooms in one iPhone-style list, live updates
    market.py    the market at a glance (/brokerage/market) and the home page's market strip
    about.py     /brokerage/about: what is built, what the build cost, how to build what comes next
    samples.py   POST /brokerage/samples: hide or show sample rows for this browser
    cli.py       `flask brokerage make-manager`, `sample-deals`, `seed-market` and `clear-samples`

Every page uses templates/brokerage/layout.html (its own phone-first layout, no inline
scripts) and reads only brokerage-workspace rows through access.scoped / access.get_or_404.
"""
import os

from flask import Blueprint

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

THEMES = ("dark", "light")  # cp_theme cookie values; anything else means "follow the device"

bp = Blueprint("brokerage", __name__, url_prefix="/brokerage",
               static_folder=os.path.join(_APP_DIR, "static"), static_url_path="/static")


@bp.app_template_filter("brk_money")
def _money(value):
    if value is None:
        return ""
    value = round(value)
    if abs(value) >= 1e9:
        return f"${value / 1e9:,.2f}B"
    if abs(value) >= 1e6:
        return f"${value / 1e6:,.2f}M"
    return f"${value:,.0f}"


@bp.app_template_filter("brk_price")
def _price(value):
    """$2.35, $38.52, $1,250.00: unit prices keep their cents."""
    if value is None:
        return ""
    return f"${value:,.2f}"


@bp.app_template_filter("brk_qty")
def _qty(value):
    if value is None:
        return ""
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


@bp.record_once
def _template_globals(state):
    """Constants and formatters as Jinja globals, so imported macros see them too."""
    from platform_app.apps.brokerage import access, brand, constants, present
    state.app.jinja_env.globals.update(brk=constants, brk_label=constants.label, brk_phone=access.format_phone,
                                       cp_brand=brand.brand, cp_price_unit=present.price_unit,
                                       cp_unit_price=present.unit_price, cp_tenor=present.tenor, cp_notional=present.notional)


# Errors raised inside brokerage pages keep the brokerage shell. The HTTP name stays in the page.
# A 404 never says whether the thing exists: it may simply not be shared with this member.
_ERRORS = {
    400: ("Bad Request", "That could not be done.", "Reload the page and try again."),
    403: ("Forbidden", "Your account cannot open this page.", "If you think it should, ask a desk manager."),
    404: ("Not Found", "Nothing here, or it is not shared with you.",
          "Check the address, or go back to the Market Book."),
}


def _error_page(exc):
    from flask import render_template
    code = getattr(exc, "code", 404)
    title, message, hint = _ERRORS.get(code, _ERRORS[404])
    described = getattr(exc, "description", None)
    if code == 400 and described and described != type(exc).description:
        message = described
    return render_template("brokerage/error.html", code=code, title=title, message=message, hint=hint), code


for _code in _ERRORS:
    bp.register_error_handler(_code, _error_page)


@bp.app_context_processor
def _brokerage_globals():
    from flask import has_request_context, request
    if not has_request_context() or (request.blueprint != "brokerage" and request.endpoint != "site_root"):
        return {}
    from platform_app.apps.brokerage import access, queries, samples
    member = access.current_member()
    theme = request.cookies.get("cp_theme")
    return {"brk_member": member,
            "brk_unread": queries.unread_total(member) if member is not None else 0,
            "brk_hide_samples": samples.hidden(),
            "cp_theme": theme if theme in THEMES else ""}
