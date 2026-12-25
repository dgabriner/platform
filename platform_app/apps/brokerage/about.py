"""Content for the About page (/brokerage/about): what is built, what the build cost, and how to build
what comes next. Kept as data so tests can check that the parts add up to the totals the page states.

Measured figures come from two places: the token usage recorded in the build sessions' logs (each
model reply counted once, priced at Anthropic's list prices of December 2026) and the code on main
after the calm design upgrade (PR #40, live 2026-12-24 15:28 Pacific). Everything else is an estimate
and is labelled as one. No personal data: the builder is "the product owner".
"""

AS_OF = "December 24, 2026"

# --- the build at a glance (measured) ------------------------------------------------------------
BUILD_TIME = "23 hours"
TEST_FUNCTIONS = 473
FIGURES = [
    (BUILD_TIME, "from the first commit to the redesign going live"),
    ("~10 hours", "of active AI agent work"),
    ("$263", "of AI compute at API list prices"),
    ("17,268", "lines of code, tests, styles and docs"),
    (f"{TEST_FUNCTIONS}", "automated tests, run on two databases"),
    ("9", "releases merged to Live, each through CI"),
]

TIMELINE = [
    ("Dec 23, 4:38 pm", "First commit: an empty app shell on the platform."),
    ("Dec 23, evening", "Foundation: members, phone and PIN sign-in, QR invites, listings, deal rooms, live chat."),
    ("Dec 24, early", "Texting, contacts, the market at a glance, sample market data and security fixes."),
    ("Dec 24, morning", "The new name and identity, design system, Market Book, instrument pages and fonts."),
    ("Dec 24, midday", "Privacy fixes, structured negotiations with a new database table, The Desk queues."),
    ("Dec 24, 3:28 pm", "The calm design upgrade live: audience palette, lighter screens, smoother page changes."),
]

# --- what is built (measured: on main) -----------------------------------------------------------
CAPABILITIES = [
    ("Membership and access", [
        "Invite only: QR invites with a preset role, a use limit and an expiry; a confidentiality agreement at join.",
        "Phone and PIN sign-in, keep me signed in, a 15 minute pause after 5 wrong PINs and a hard lock after 10.",
        "Single use PIN reset links that expire in 24 hours; sign out everywhere when a PIN changes.",
        "Four roles (seller, buyer, broker, desk manager), each member shown to the market by an anonymous label.",
    ]),
    ("Market Book", [
        "Electricity, renewable PPAs, natural gas, RECs, carbon credits, storage and capacity, each with its own colour.",
        "Filters by region, instrument, pricing, size, start dates and term; search by reference or hub; sort and pages.",
        "Instrument pages with an asking price, a commercial terms sheet and comparable listings for context.",
        "A split view on wide screens, keyboard navigation and a search dialog on every page.",
        "Firm or indicative interest with time limits; notional value only where it is meaningful.",
    ]),
    ("Selling interest", [
        "Post and edit listings with field by field validation and a guard against contact details in free text.",
        "Status changes (active, paused, withdrawn, under contract) and a list of your own interests with counts.",
        "Sample listings built from public market information, always labelled as samples.",
    ]),
    ("Deal rooms and negotiations", [
        "One room per listing and buyer, moving through inquiry, negotiating, identities shared, contract and close.",
        "Proposals and counterproposals with a comparison against the previous terms; accept or withdraw; expiry.",
        "Names, phones and companies revealed only when the buyer and the seller both agree.",
        "Document sharing after the reveal (PDF, images, Word, up to 10 MB) and a read only view for desk managers.",
        "Agreeing records the terms. Nothing executes, confirms or settles a trade.",
    ]),
    ("Messages and network", [
        "Direct messages with live updates, delivered and read receipts, retry on failure and search.",
        "Brokers keep a network of contacts, paste many at once and share a listing by text with a join link.",
        "A shared with me inbox and an unread count that follows you across pages.",
    ]),
    ("Market Intelligence", [
        "Activity figures, a deal board by region and instrument, price bands, volume by start quarter and a pipeline.",
        "Public reference prices, each with its source, date and a confidence label.",
    ]),
    ("The Desk, for managers", [
        "Queues that need attention: firm terms expiring, terms awaiting a response, agreed but not revealed, quiet inquiries.",
        "Members (lock, unlock, disable, roles), QR invites, PIN reset links and the latest deal rooms.",
    ]),
    ("Design, privacy and engineering", [
        "Phone first: a bottom tab bar on phones, a rail on desktop, dark and light themes, home screen install.",
        "Readable contrast in both themes, visible focus, reduced motion respected, self hosted fonts.",
        "Every query scoped to the workspace; join and PIN tokens kept out of logs; no third party requests.",
        "13 data models, 46 pages and actions, CI on SQLite and Postgres for every change, deployed automatically.",
    ]),
]

CODE = [  # non-blank lines on main (measured)
    ("Application code (Python)", 6116),
    ("Automated tests", 6014),
    ("Page templates", 2001),
    ("Styles", 1137),
    ("Specs and guides", 795),
    ("Browser scripts", 524),
    ("Database migrations", 442),
    ("Brand files and font licences", 239),
]
CODE_TOTAL = 17268

# --- what it cost (measured) ----------------------------------------------------------------------
PRICES_NOTE = ("Claude Opus 5.5 list prices: $4 per million input tokens, $20 per million output tokens, "
               "$0.20 per million tokens re-read from cache, $5 or $8 per million written to cache.")

COST_PHASES = [  # (phase, what it covered, model calls, dollars)
    ("Foundation", "The first build as the Anonymous Brokerage, access to the platform's apps, planning. "
                   "Includes some platform setup and the deploy pipeline.", 1306, 136),
    ("Identity and product", "New name, design system, Market Book, instrument pages, privacy fixes, "
                     "structured negotiations, The Desk.", 1114, 104),
    ("Calm design", "Audience palette, simpler screens, smoother page changes, review fixes.", 194, 23),
]
COST_TOTAL = 263
CALLS_TOTAL = 2614

COST_KINDS = [  # (what the money paid for, percent of the total, largest remainder rounding; new input under 1 percent)
    ("Re-reading the conversation from cache", 54),
    ("Writing the conversation to cache", 25),
    ("Writing code, tests and answers", 21),
]
HELPER_SHARE = 44  # percent spent by helper agents: parallel audits, independent reviews, workflows

TOKENS = [
    ("715 million", "tokens processed, 98 percent of them re-read from cache"),
    ("2.8 million", "tokens written by the model"),
    ("2,614", "model calls by 5 sessions and 28 helper agents"),
    ("3,089", "tool actions: reading, editing, running tests, screenshots, git"),
    ("about 40", "messages from the product owner"),
    ("$0", "extra cash: the usage fell within an existing Claude plan with extra usage switched off"),
]

# --- traditional delivery (estimate) --------------------------------------------------------------
EFFORT = [  # (area, person-days)
    ("Sign-in, invites, PIN resets, roles and anonymous labels", 12),
    ("Listings, validation and status", 7),
    ("Market Book and instrument pages", 9),
    ("Deal rooms, live chat, identity reveal and documents", 13),
    ("Structured negotiations", 10),
    ("Direct messages", 9),
    ("Network and sharing", 7),
    ("Market Intelligence", 7),
    ("The Desk and member admin", 9),
    ("Design system, themes and responsive layout", 20),
    ("Sample data and admin commands", 5),
    ("Privacy and security hardening", 6),
    ("CI and deployment", 4),
]
EFFORT_BUILD = 118
EFFORT_TESTS = 35       # about 30 percent on top of the build
EFFORT_MANAGEMENT = 31  # project management, QA and review, about 20 percent
EFFORT_TOTAL = 184      # about 8.4 person-months; realistic range 130 to 260 person-days

DELIVERY = [  # (who builds it, cost range, calendar time)
    ("US in-house team", "$135K to $170K (range $95K to $240K)", "3 to 4 months"),
    ("US agency", "$220K to $330K", "3 to 4 months"),
    ("Senior freelancer", "$150K to $220K", "9 to 12 months"),
    ("Offshore team", "$50K to $90K", "4 to 6 months"),
]

# --- future AI-led development (estimates, except the measured re-pricing column) -----------------
MODELS = [  # (model, same tokens re-priced [measured], broad prompting, focused prompting)
    ("Claude Haiku 5.5", "$48", "$90 to $200, may not finish the harder parts", "$5 to $15, high quality risk"),
    ("Claude Sonnet 5.6", "$131", "$145 to $195", "$35 to $60"),
    ("Claude Opus 5.5 (used)", "$263", "$263 (actual)", "$70 to $115"),
    ("Claude Fable 5.2", "$385", "$290 to $500", "$100 to $170"),
    ("Claude Fable 5.2, fast mode", "about $770", "$800 to $1,500, more at maximum effort", "$200 to $350"),
]
HYBRID = "$25 to $60"  # the strongest model plans and reviews, a cheaper one builds

PLAYBOOK = [
    ("One slice, one session, one spec",
     "Start each feature in a fresh session from a written spec with acceptance criteria. Long sessions "
     "re-read their whole history on every step; that re-reading was over half of this build's cost."),
    ("Plan high, build lower, review independently",
     "Let the strongest model write the plan and review the result, a cheaper model make the edits, and a "
     "separate reviewer agent check the change before merge. Reviews here caught nine real issues in one release."),
    ("Keep context small",
     "Stay under about 100,000 tokens of context. It cuts re-reading by half or more and keeps cheaper models "
     "in their lowest price tier."),
    ("Use helper agents on purpose",
     "Helpers cost 44 percent of this build. Use them, on a cheaper model, for wide reading and audits; skip "
     "parallel workflows for small changes."),
    ("Tests are the contract",
     "Run the targeted tests while working and the full suite plus CI on two databases before merge. "
     "Exact markup tests let an agent redesign screens without breaking behaviour."),
    ("People decide, agents do",
     "The product owner sets scope, approves money, data, legal and anything risky, and merges or delegates "
     "merging. Agents write, test, review, deploy and check Live."),
]

ROADMAP = [  # (next feature, traditional person-days, AI cost broad, AI cost focused)
    ("Buying interest and explainable match suggestions", "15 to 20", "$30 to $50", "$12 to $20"),
    ("Join and PIN tokens out of the web address", "3 to 5", "$8 to $15", "$3 to $6"),
    ("Transaction record page with an export", "6 to 10", "$15 to $25", "$6 to $10"),
    ("Registry, vintage and certification fields per instrument", "6 to 8", "$15 to $25", "$6 to $10"),
    ("Watchlists, saved views and notification settings", "8 to 12", "$20 to $30", "$8 to $12"),
    ("Price history from recorded observations", "6 to 10", "$15 to $25", "$6 to $10"),
]
ROADMAP_TOTAL = ("44 to 65", "$103 to $170", "$41 to $68")

OUTSIDE_AI = [
    "Production hosting on Postgres with pinned releases instead of following main.",
    "A professional security test.",
    "Legal and compliance review for an energy and environmental commodity brokerage.",
    "Licensed live price data.",
    "Real members, research with them and support.",
]

METHOD = [
    "Tokens were counted from the logs of every session that built this app, counting each model reply once, "
    "and priced at Anthropic's list prices of December 10, 2026.",
    "Code was counted on main as non-blank lines, each file once; tests are test functions in the app and the "
    "platform test for token redaction. The plan status comes from the Claude app's usage panel.",
    "Other models are priced on the same tokens. How many tokens another model or prompting style would need "
    "is a judgment, not a measurement, and could be off by 30 to 50 percent.",
    "Traditional figures are a feature by feature estimate at typical US and offshore rates; a standard "
    "industry formula (COCOMO) gives a higher ceiling of about 27 person-months.",
    "Not included: work by other AI tools on the wider platform, unrelated sessions, and the work after the "
    "redesign, this page included.",
]
