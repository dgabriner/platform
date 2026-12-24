"""Counterparty brand: the one place the product's public name and lines live.

The name is provisional. Templates read the Jinja global `cp_brand`; Python code calls
`brand()`. Override per deployment without a code change, in the app config or the
environment (platform.env on the server):

    BROKERAGE_BRAND_NAME        "Counterparty"
    BROKERAGE_BRAND_DESCRIPTOR  "Private Markets & Brokerage"
    BROKERAGE_BRAND_TAGLINE     "Where markets meet."

Internal names (the `brokerage` package and blueprint, `brk_` tables, endpoints, the
workspace slug) are deliberately not branded, so a rename never needs a migration.
"""
import os
from dataclasses import dataclass

from flask import current_app, has_app_context

NAME = "Counterparty"
DESCRIPTOR = "Private Markets & Brokerage"
TAGLINE = "Where markets meet."


@dataclass(frozen=True)
class Brand:
    name: str
    descriptor: str
    tagline: str


def brand() -> Brand:
    """The brand for this app, with any BROKERAGE_BRAND_* settings applied."""
    cfg = current_app.config if has_app_context() else {}

    def pick(key, default):
        value = str(cfg.get(key) or os.environ.get(key) or "").strip()
        return value[:60] or default

    return Brand(name=pick("BROKERAGE_BRAND_NAME", NAME),
                 descriptor=pick("BROKERAGE_BRAND_DESCRIPTOR", DESCRIPTOR),
                 tagline=pick("BROKERAGE_BRAND_TAGLINE", TAGLINE))
