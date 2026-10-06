"""Seed content for the oil scarcity thesis (W1.3). Claims and falsifiers from the design
and oil-scarcity-thesis-map; series links wait for W1.4."""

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
