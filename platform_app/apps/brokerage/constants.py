"""Choice lists for the Anonymous Brokerage. Each list is (value, label) in display order.

Values are stored in the database; labels are shown. Add new values at the end of a list and
never rename a stored value (rows would stop matching).
"""

WORKSPACE_SLUG = "brokerage"
WORKSPACE_NAME = "Anonymous Brokerage"

ROLES = (("seller", "Seller"), ("buyer", "Buyer"), ("broker", "Broker"))
ROLE_VALUES = tuple(v for v, _ in ROLES)

MEMBER_STATUSES = ("active", "disabled")

ENERGY_TYPES = (
    ("power", "Electricity"),
    ("renewable_ppa", "Renewable PPA"),
    ("natural_gas", "Natural gas"),
    ("recs", "RECs"),
    ("carbon", "Carbon credits"),
    ("storage", "Storage / capacity"),
    ("other", "Other"),
)

REGIONS = (
    ("CAISO", "California (CAISO)"),
    ("ERCOT", "Texas (ERCOT)"),
    ("PJM", "Mid-Atlantic (PJM)"),
    ("MISO", "Midwest (MISO)"),
    ("NYISO", "New York (NYISO)"),
    ("ISONE", "New England (ISO-NE)"),
    ("SPP", "Southwest Power Pool (SPP)"),
    ("WEST", "West, non-CAISO"),
    ("SOUTHEAST", "Southeast"),
    ("CANADA", "Canada"),
    ("OTHER", "Other"),
)

UNITS = (
    ("MWh", "MWh"),
    ("MW", "MW"),
    ("MMBtu", "MMBtu"),
    ("Dth", "Dth"),
    ("REC", "RECs"),
    ("tCO2e", "tCO2e"),
)

SHAPES = (
    ("", "Not specified"),
    ("baseload", "Baseload (7x24)"),
    ("peak", "On-peak"),
    ("offpeak", "Off-peak"),
    ("shaped", "Shaped"),
    ("as_generated", "As generated"),
)

PRICE_TYPES = (
    ("fixed", "Fixed price"),
    ("index", "Index plus adder"),
    ("negotiable", "Negotiable"),
)

LISTING_STATUSES = (
    ("active", "Active"),
    ("paused", "Paused"),
    ("under_contract", "Under contract"),
    ("closed", "Closed"),
    ("withdrawn", "Withdrawn"),
)

ROOM_STAGES = (
    ("inquiry", "Inquiry"),
    ("negotiating", "Negotiating"),
    ("revealed", "Identities shared"),
    ("contract", "In contract"),
    ("closed", "Closed"),
    ("declined", "Declined"),
)

SORTS = (
    ("new", "Newest"),
    ("start", "Soonest start"),
    ("big", "Largest"),
    ("small", "Smallest"),
)

# Limits used by forms and checks.
QUANTITY_MAX = 1e9
PRICE_MAX = 1e7
TOTAL_VALUE_MAX = 1e11
TERM_MONTHS_MAX = 360
DETAILS_MAX = 2000
MESSAGE_MAX = 4000
NOTE_MAX = 500
PAGE_SIZE = 20

INVITE_DEFAULT_USES = 25
INVITE_MAX_USES = 500
INVITE_DEFAULT_DAYS = 7
INVITE_MAX_DAYS = 90
SHARE_INVITE_DAYS = 14
PIN_RESET_HOURS = 24

PIN_SOFT_LOCK_AFTER = 5       # wrong PINs in a row before a 15 minute lock
PIN_SOFT_LOCK_MINUTES = 15
PIN_HARD_LOCK_AFTER = 10      # wrong PINs in a row before a manager has to unlock

UPLOAD_MAX_BYTES = 10 * 1024 * 1024
ROOM_DOCS_MAX = 30            # documents per deal room
ROOM_MESSAGES_PER_MINUTE = 30 # per member, per room
UPLOAD_TYPES = {  # extension -> content type served on download
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def label(choices, value, default=""):
    """Label for a stored value, or `default` (the raw value when default is None)."""
    for v, text in choices:
        if v == value:
            return text
    return value if default is None else default
