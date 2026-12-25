"""Seed content for World Data theses (oil, rates, BTC, shipping). Claims and falsifiers
from the design maps; series links attach only when the series row exists."""

# ---------------------------------------------------------------------------
# Oil (oil_energy) - existing W1 seed
# ---------------------------------------------------------------------------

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
    ("eia", "PET.RWTC.D", "support", None),       # EIA WTI only if someone added it
    ("fred", "DCOILBRENTEU", "support", None),
    ("fred", "DCOILWTICO", "support", None),
    ("fred", "DHHNGSP", "context", None),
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

# ---------------------------------------------------------------------------
# Rates (rates) - higher-for-longer / sticky inflation vs cut cycle
# ---------------------------------------------------------------------------

RATES_THESIS = {
    "title": "Higher for longer: sticky inflation vs cut cycle (fake seed)",
    "summary": (
        "Working thesis: policy rates and real yields stay higher for longer as goods and "
        "services inflation stick above the comfortable path. The cut cycle is slower and "
        "shallower than forwards price. Seeded for demo use only."
    ),
    "status": "active",
    "domain": "rates",
}

RATES_CLAIMS = [
    ("Sticky inflation keeps the Fed patient: core and services prints stay above the "
     "comfortable path into 2027.", "claim", "support", 1),
    ("Real yields stay elevated: 10y real and nominal do not collapse into a deep cut cycle.",
     "claim", "support", 2),
    ("Employment softens gradually without a hard break that forces emergency cuts.",
     "claim", "support", 3),
    ("Curve stays restrictive: front-end policy and term premia do not reprice to rapid easing.",
     "claim", "support", 4),
    ("Fed delivers 75bp+ of cuts in a quarter while inflation is still above target.",
     "falsifier", "weaken", 10),
    ("Unemployment jumps through a clear break that triggers a full easing cycle.",
     "falsifier", "weaken", 11),
    ("Real 10y yields collapse as forwards price a deep cut path and it sticks.",
     "falsifier", "weaken", 12),
]

RATES_SERIES_PREFS = [
    ("fred", "FEDFUNDS", "support", None),
    ("fred", "DGS10", "support", None),
    ("fred", "DGS2", "support", "Curve stays restrictive"),
    ("derived", "DGS10_MINUS_DGS2", "context", "Curve stays restrictive"),
    ("fred", "T10YIE", "context", None),
    ("fred", "UNRATE", "context", "Employment softens gradually"),
    ("fred", "CPIAUCSL", "support", "Sticky inflation keeps"),
    ("fred", "PCEPILFE", "support", "Sticky inflation keeps"),
    ("bls", "CUUR0000SA0", "support", "Sticky inflation keeps"),
    ("fred", "A191RL1Q225SBEA", "context", None),
    ("fred", "INDPRO", "context", "Employment softens gradually"),
    ("fred", "DTWEXBGS", "context", None),
    ("fake", "FAKE-BOND-DEMO", "context", None),
]

RATES_EVIDENCE = [
    ("Seed note: cut path still shallow vs sticky prints (fake)",
     "Demo manual note: forwards still price more easing than sticky inflation and elevated "
     "real yields support. Replace with real research notes.",
     "support", "Sticky inflation keeps"),
    ("Seed note: watch for employment break (fake)",
     "Demo falsifier watch: if unemployment jumps through a clear break, the higher-for-longer "
     "edge weakens fast. Manual seed only.",
     "weaken", "Unemployment jumps through"),
]

# ---------------------------------------------------------------------------
# BTC / crypto - leveraged liquidity / risk asset (not digital oil)
# ---------------------------------------------------------------------------

BTC_THESIS = {
    "title": "BTC as leveraged liquidity risk asset (fake seed)",
    "summary": (
        "Working thesis: Bitcoin behaves more like a leveraged liquidity and risk asset that "
        "tracks real rates and USD liquidity than like digital oil. Correlation with risk-on "
        "and rate paths matters more than commodity scarcity narratives. Seeded for demo; "
        "no exchange APIs."
    ),
    "status": "active",
    "domain": "crypto",
}

BTC_CLAIMS = [
    ("BTC tracks real rates and USD liquidity more than oil or scarcity narratives.",
     "claim", "support", 1),
    ("Spot ETF flows and risk-on appetite dominate near-term direction over mining cost.",
     "claim", "support", 2),
    ("Leverage and beta to risk assets stay high: drawdowns align with liquidity squeezes.",
     "claim", "support", 3),
    ("BTC decouples from real rates and equities for a sustained stretch while oil leads.",
     "falsifier", "weaken", 10),
    ("Spot ETF flows flip to sustained net outflows through a full quarter.",
     "falsifier", "weaken", 11),
    ("Mining hash and economics show clear capitulation that dominates the liquidity story.",
     "falsifier", "weaken", 12),
]

# No fake crypto series in demo seed; prefs skip silently. Prefer bond/equity proxies if present.
BTC_SERIES_PREFS = [
    ("fake", "FAKE-SPY-DEMO", "context", None),
    ("fake", "FAKE-BOND-DEMO", "context", "BTC tracks real rates"),
    ("fred", "DGS10", "context", None),
    ("fred", "DTWEXBGS", "context", "BTC tracks real rates"),
    ("fred", "T10YIE", "context", None),
]

BTC_EVIDENCE = [
    ("Seed note: liquidity beta over digital oil (fake)",
     "Demo manual note: treat BTC as risk/liquidity beta first. No live exchange keys in this "
     "seed. Replace with real research notes.",
     "support", "BTC tracks real rates"),
    ("Seed note: watch ETF outflow and decoupling (fake)",
     "Demo falsifier watch: sustained ETF outflows or a clean decoupling from real rates would "
     "weaken the liquidity thesis. Manual seed only.",
     "weaken", "Spot ETF flows flip"),
]

# ---------------------------------------------------------------------------
# Shipping / containers - route-constrained, lane-bifurcated freight
# ---------------------------------------------------------------------------

SHIPPING_THESIS = {
    "title": "Container shipping stays route-constrained and volatile (fake seed)",
    "summary": (
        "Working thesis: global container shipping stays volatile, route-constrained, and "
        "expensive on disrupted lanes. Gulf and conflict lanes stay extreme while trunk "
        "Asia-Europe stays elevated but not Covid-peak. Bunker and war-risk costs feed oil "
        "demand and goods CPI. Seeded from the shipping containers thesis map for demo use only."
    ),
    "status": "active",
    "domain": "shipping",
}

SHIPPING_CLAIMS = [
    ("Route volatility: chokepoint risk (Hormuz, Red Sea, Panama, Suez) keeps schedules "
     "unstable into 2027.", "claim", "support", 1),
    ("Lane bifurcation: Gulf and conflict lanes stay extreme while Asia-Europe stays elevated "
     "but not Covid-peak.", "claim", "support", 2),
    ("Effective capacity stays tight: reroutes and charter demand absorb fleet even as the "
     "orderbook grows.", "claim", "support", 3),
    ("Cost pass-through: bunker, war risk, and detention feed goods CPI and oil demand.",
     "claim", "support", 4),
    ("Hedge markets thicken: freight becomes a first-class macro risk via FFAs and options.",
     "claim", "support", 5),
    ("Stable Suez and Hormuz transit resumes and war-risk insurance normalizes.",
     "falsifier", "weaken", 10),
    ("Gulf premiums collapse to trunk lane levels.", "falsifier", "weaken", 11),
    ("Charter rates crash as Red Sea normalizes and 2027-28 deliveries hit.",
     "falsifier", "weaken", 12),
    ("Fuel surcharges unwind and haul lengths normalize despite oil still high.",
     "falsifier", "weaken", 13),
    ("Freight derivatives liquidity fades as seas calm.", "falsifier", "weaken", 14),
]

# Share oil-linked bunker/CPI where series exist; skip missing. No invented live freight keys.
SHIPPING_SERIES_PREFS = [
    ("fake", "FAKE-CRUDE-DEMO", "support", "Cost pass-through"),
    ("fake", "FAKE-DIESEL-DEMO", "support", "Cost pass-through"),
    ("fake", "FAKE-ENERGY-DEMO", "context", None),
    ("bls", "CUUR0000SA0", "context", "Cost pass-through"),
    ("fred", "DCOILBRENTEU", "context", None),
    ("fred", "DHHNGSP", "context", "Cost pass-through"),
]

SHIPPING_EVIDENCE = [
    ("Seed note: Gulf extreme vs trunk elevated (fake)",
     "Demo manual note: lane bifurcation is the near-term edge. Gulf multiples stay far above "
     "trunk Asia-Europe moves. Replace with real research notes.",
     "support", "Lane bifurcation"),
    ("Seed note: watch Red Sea normalization (fake)",
     "Demo falsifier watch: clear return of Suez/Red Sea schedules plus insurance collapse "
     "would unwind the route-volatility claim. Manual seed only.",
     "weaken", "Stable Suez and Hormuz"),
]

# Demo RSS feeds (enabled). Bodies come from fixtures/rss offline; URLs are the canonical ones.
# (name, kind, url, poll_minutes)
DEMO_FEEDS = [
    ("Techmeme (demo fixture)", "rss", "https://www.techmeme.com/feed.xml", 60),
    ("EIA Today in Energy (demo fixture)", "rss", "https://www.eia.gov/rss/todayinenergy.xml", 180),
    ("EIA Today in Energy page (browser fixture)", "browser_page",
     "https://www.eia.gov/todayinenergy/", 360),
]

# Real RSS feeds for production (`flask data schedule-catalog`). Fetched live only when
# CONNECTOR_ALLOW_NETWORK is true; never served from fixtures. Demo seed keeps DEMO_FEEDS.
# (name, kind, url, poll_minutes)
REAL_FEEDS = [
    ("EIA Today in Energy", "rss", "https://www.eia.gov/rss/todayinenergy.xml", 360),
    ("Techmeme", "rss", "https://www.techmeme.com/feed.xml", 120),
]

# Ordered list of (thesis_dict, claims, series_prefs, evidence) for seed().
# starter_data() uses only this list so production starter stays the original four theses.
SEEDED_THESES = [
    (OIL_THESIS, OIL_CLAIMS, OIL_SERIES_PREFS, OIL_EVIDENCE),
    (RATES_THESIS, RATES_CLAIMS, RATES_SERIES_PREFS, RATES_EVIDENCE),
    (BTC_THESIS, BTC_CLAIMS, BTC_SERIES_PREFS, BTC_EVIDENCE),
    (SHIPPING_THESIS, SHIPPING_CLAIMS, SHIPPING_SERIES_PREFS, SHIPPING_EVIDENCE),
]

# Demo-only research projects. Not loaded by starter_data().
FX_THESIS = {
    "title": "USD/MXN tracks rate differentials and risk appetite (fake seed)",
    "summary": (
        "Working thesis: USD/MXN is driven more by US-Mexico rate differentials, dollar "
        "liquidity, and risk appetite than by a single commodity narrative. Seeded for demo "
        "use only."
    ),
    "status": "active",
    "domain": "fx",
}

FX_CLAIMS = [
    ("A wider US-Mexico rate gap supports a firmer dollar versus the peso.",
     "claim", "support", 1),
    ("Risk-off episodes lift USD/MXN even when the rate gap is stable.",
     "claim", "support", 2),
    ("USD/MXN mean-reverts while the broad dollar index trends the other way for a quarter.",
     "falsifier", "weaken", 10),
]

FX_SERIES_PREFS = [
    ("fake", "FAKE-MXN-DEMO", "support", None),
    ("fred", "DTWEXBGS", "context", None),
    ("fred", "DGS2", "context", "A wider US-Mexico rate gap"),
    ("fake", "FAKE-BOND-DEMO", "context", None),
]

FX_EVIDENCE = [
    ("Seed note: peso tracks dollar liquidity (fake)",
     "Demo manual note: treat USD/MXN as a rates and risk cross. Replace with real notes.",
     "support", "A wider US-Mexico rate gap"),
]

AG_THESIS = {
    "title": "Agricultural commodities stay weather and freight sensitive (fake seed)",
    "summary": (
        "Working thesis: wheat, corn, and soy prices stay sensitive to weather, freight, and "
        "energy costs rather than settling into a quiet surplus regime. Seeded for demo use only."
    ),
    "status": "active",
    "domain": "agriculture",
}

AG_CLAIMS = [
    ("Freight and diesel costs keep a floor under delivered grain prices.",
     "claim", "support", 1),
    ("Weather shocks still dominate season-to-season wheat and corn volatility.",
     "claim", "support", 2),
    ("A full season of normal weather and cheap freight rebuilds stocks and caps prices.",
     "falsifier", "weaken", 10),
]

AG_SERIES_PREFS = [
    ("fake", "FAKE-WHEAT-DEMO", "support", None),
    ("fake", "FAKE-CORN-DEMO", "support", "Weather shocks still dominate"),
    ("fake", "FAKE-SOY-DEMO", "context", None),
    ("fake", "FAKE-DIESEL-DEMO", "context", "Freight and diesel costs"),
]

AG_EVIDENCE = [
    ("Seed note: grains still freight sensitive (fake)",
     "Demo manual note: delivered grain prices still carry freight and diesel. Replace later.",
     "support", "Freight and diesel costs"),
]

DEMO_RESEARCH_THESES = [
    (FX_THESIS, FX_CLAIMS, FX_SERIES_PREFS, FX_EVIDENCE),
    (AG_THESIS, AG_CLAIMS, AG_SERIES_PREFS, AG_EVIDENCE),
]

DEMO_RELATED_EDGES = [
    ("fx", "rates", "correlates", "Rate differentials and the peso."),
    ("fx", "crypto", "correlates", "Risk appetite overlap; not causal."),
    ("agriculture", "oil_energy", "correlates", "Energy costs feed farm and freight costs."),
    ("agriculture", "shipping", "driven_by", "Freight costs affect delivered grain prices."),
]

DEMO_QUESTIONS = [
    ("oil_energy", "question", "Are diesel cracks still leading crude, or has that spread closed?"),
    ("rates", "hypothesis", "Sticky services inflation keeps real yields elevated into 2027."),
    ("rates", "alternative", "A labor-market break forces a faster cut cycle than forwards price."),
    ("crypto", "question", "Does BTC still trade as liquidity beta when real yields rise?"),
    ("fx", "gap", "No stored Banxico policy rate series is linked yet."),
    ("agriculture", "question", "Are wheat moves explained more by weather or by freight?"),
    ("shipping", "question", "Have trunk Asia-Europe rates decoupled from Gulf lane stress?"),
]

# ---------------------------------------------------------------------------
# Related-thesis edges (W2.3): (from_domain, to_domain, role, optional note)
# Matched by domain after theses exist. Idempotent on (workspace, from, to).
# ---------------------------------------------------------------------------

RELATED_EDGES = [
    ("shipping", "oil_energy", "driven_by", "Bunker and war-risk costs follow oil."),
    ("oil_energy", "shipping", "correlates", "Freight and bunker move with oil stress."),
    ("shipping", "rates", "drives", "Freight and inventory buffers feed goods CPI."),
    ("shipping", "crypto", "correlates", "Geo risk-off hits trade confidence and risk assets."),
    ("rates", "crypto", "correlates", "Liquidity and real rates path."),
    ("crypto", "rates", "correlates", "Risk appetite mirrors rate path."),
    ("oil_energy", "rates", "drives", "Energy cost-push into sticky inflation."),
    ("oil_energy", "crypto", "correlates", "Loose risk/geo overlap; not causal."),
]
