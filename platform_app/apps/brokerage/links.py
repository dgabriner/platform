"""Public links and QR codes for invites, shares and PIN resets.

    external_url("brokerage.join", token=t)   absolute URL (BROKERAGE_PUBLIC_URL wins when set)
    qr_svg(url)                               inline <svg> markup (Markup), no script, no image file

BROKERAGE_PUBLIC_URL (for example https://platform.sourflour.org) pins the scheme and host of
links that leave the site in a QR code or text message, so a proxy that rewrites the Host
header can never put someone else's host into an invite.
"""
from __future__ import annotations

import io
import os

from flask import current_app, url_for
from markupsafe import Markup


def external_url(endpoint: str, **values) -> str:
    base = (current_app.config.get("BROKERAGE_PUBLIC_URL") or os.environ.get("BROKERAGE_PUBLIC_URL") or "").strip()
    if base:
        return base.rstrip("/") + url_for(endpoint, **values)
    return url_for(endpoint, _external=True, **values)


def qr_svg(data: str, *, scale: int = 6, label: str = "QR code") -> Markup:
    """The QR code for `data` as inline SVG markup (dark modules on white, quiet zone kept)."""
    import segno
    qr = segno.make(data, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=scale, border=2, dark="#0f3d3e", light="#ffffff", xmldecl=False,
            svgns=True, title=label, svgclass="brk-qr-svg", lineclass=None, omitsize=True)
    return Markup(buf.getvalue().decode("utf-8"))
