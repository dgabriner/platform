"""Seed content for the oil scarcity thesis (W1.3/W1.4). Claims and falsifiers from the
design and oil-scarcity-thesis-map; series links attach only when the series row exists."""

OIL_THESIS = {
    "title": "Oil more scarce, valuable, costly, and volatile (fake seed)",
    "summary": (
        "Working thesis: oil becomes more scarce, more valuable, more costly, and more "
        "volatile. Near-term scarcity is largely consensus; the edge is that 2027 and beyond "
        "stay tighter than the agencies and the curve expect. Seeded from the oil scarcity "
        "thesis map for demo use only."
    ),
    "status": "active",
    "domain": "oil_energy",
}

# (text, kind, expected_effect, sort_order)
OIL_CLAIMS = [
    ("Volatility is the strongest near-term claim: larger and more frequent price swings "
     "after the acute crisis.", "claim", "support", 1),
    ("Cost is rising and sticky: marginal barrels cost more to find, develop, insure and move "
     "even after the war premium fades.", "claim", "support", 2),
    ("Scarcity and value edge is 2027+: inventories and the curve stay tighter than IEA/EIA "
     "normalization implies.", "claim", "support", 3),
    ("Diesel and refining tightness is sharper than crude: middle distillates and cracks lead.",
     "claim", "support", 4),
    ("Brent averages below $75 for a quarter with normal Gulf flows.", "falsifier", "weaken", 10),
    ("Global inventories rebuild to 2025 levels on the agency schedule.", "falsifier", "weaken", 11),
    ("The Brent curve flips into sustained contango.", "falsifier", "weaken", 12),
    ("Diesel margins and cracks normalize to pre-2026 ranges.", "falsifier", "weaken", 13),
    ("EV adoption re-accelerates enough to cut oil demand faster than expected.",
     "falsifier", "weaken", 14),
    ("Upstream investment returns above $500B and restores usable spare capacity.",
     "falsifier", "weaken", 15),
]

# Preferred demo series: (source, external_id, role, claim_text_startswith or None for thesis-level).
# Skip silently when the Series row is missing (no invented live keys).
OIL_SERIES_PREFS = [
    ("fake", "FAKE-CRUDE-DEMO", "support", None),
    ("fake", "FAKE-ENERGY-DEMO", "context", None),
    ("bls", "CUUR0000SA0", "context", None),  # all-items CPI when BLS demo seed has run
    ("fake", "FAKE-CRUDE-DEMO", "support", "Volatility is the strongest"),
    ("eia", "PET.RWTC.D", "support", None),       # WTI if someone added it
    ("fred", "DCOILBRENTEU", "support", None),    # Brent if present
    ("fred", "DCOILWTICO", "support", None),
]

# Manual evidence notes: (title, body, stance, claim_text_startswith or None)
OIL_EVIDENCE = [
    ("Seed note: curve still tight vs agency path (fake)",
     "Demo manual note: inventories and the forward curve look tighter than the IEA/EIA "
     "normalization path for 2027+. Replace with real research notes.",
     "support", "Scarcity and value edge"),
    ("Seed note: watch for inventory rebuild (fake)",
     "Demo falsifier watch: if OECD inventories rebuild to 2025 levels on schedule, "
     "the scarcity edge weakens. Manual seed only.",
     "weaken", "Global inventories rebuild"),
]

# Demo RSS feeds (enabled). Bodies come from fixtures/rss offline; URLs are the canonical ones.
# (name, kind, url, poll_minutes)
DEMO_FEEDS = [
    ("Techmeme (demo fixture)", "rss", "https://www.techmeme.com/feed.xml", 60),
    ("EIA Today in Energy (demo fixture)", "rss", "https://www.eia.gov/rss/todayinenergy.xml", 180),
    ("EIA Today in Energy page (browser fixture)", "browser_page",
     "https://www.eia.gov/todayinenergy/", 360),
]

