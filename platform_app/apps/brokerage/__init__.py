"""Counterparty (brokerage app, provisional brand; see brand.py).

Sellers list energy deals, buyers browse them anonymously, brokers share them with their
contacts, and interested parties talk in deal rooms that stay anonymous until both sides agree
to reveal. Spec: docs/specs/ab1-brokerage-prototype.md.
"""
from platform_app.core.manifest import AppManifest, NavItem

APP = AppManifest(
    name="brokerage",
    title="Counterparty",
    description="Private markets and brokerage for energy and environmental commodities",
    nav=[NavItem("Brokerage", "brokerage.home", login_required=True)],
    home_endpoint="brokerage.home",
    order=200,
    table_prefix="brk_",
    site_root=True,  # "/" opens the brokerage when no other enabled app serves "/" (the live site)
)


def seed():
    """Called by `flask seed` when the app is enabled: add a few obviously fake example rows to
    the default workspace. Keep it idempotent (do nothing if rows already exist)."""
