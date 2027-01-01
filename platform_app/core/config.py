"""Per-environment configuration. Select with APP_ENV=development|staging|production|testing.

All secrets come from environment variables (optionally loaded from a local .env file).
Numeric settings are parsed with bounds so nan, inf and overflow never become config.
"""
import os

from platform_app.core.numbers import parse_finite, parse_int

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def env_float(name, default, *, min=None, max=None, allow_negative=True) -> float:
    """Environment number, or ``default`` when unset. Inclusive bounds. Raises NotFiniteError."""
    raw = os.environ.get(name)
    return parse_finite(default if raw is None else raw, field=name, min=min, max=max,
                        allow_negative=allow_negative)


def env_int(name, default, *, min=None, max=None, allow_negative=True) -> int:
    """Environment whole number, or ``default`` when unset. Inclusive bounds. Raises NotFiniteError."""
    raw = os.environ.get(name)
    return parse_int(default if raw is None else raw, field=name, min=min, max=max,
                     allow_negative=allow_negative)


def _bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    return default if val is None else val.strip().lower() in {"1", "true", "yes", "on"}


def parse_daily_budgets(raw: str | None) -> dict:
    """CONNECTOR_DAILY_BUDGETS: "tiingo=500,fred=2000" -> {"tiingo": 500, "fred": 2000}.
    "none" as a value removes the cap for that connector. Bad input fails at startup."""
    out = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, value = part.partition("=")
        name, value = name.strip().lower(), value.strip().lower()
        if not sep or not name:
            raise RuntimeError(f"CONNECTOR_DAILY_BUDGETS: expected name=number, got {part!r}")
        if value == "none":
            out[name] = None
            continue
        if not value.isdigit():
            raise RuntimeError(f"CONNECTOR_DAILY_BUDGETS: {name} needs a whole number >= 0 or 'none', got {value!r}")
        try:
            out[name] = parse_int(value, field=name, min=0, max=10_000_000)
        except ValueError as err:
            raise RuntimeError(
                f"CONNECTOR_DAILY_BUDGETS: {name} needs a whole number >= 0 or 'none', got {value!r}"
            ) from err
    return out


def parse_role_list(raw, *, name: str) -> tuple[str, ...]:
    """'owner, Admin' -> ('owner', 'admin'). An unknown workspace role raises ValueError."""
    from platform_app.core.models.workspace import WORKSPACE_ROLES
    roles = []
    for part in str(raw or "").split(","):
        role = part.strip().lower()
        if not role:
            continue
        if role not in WORKSPACE_ROLES:
            raise ValueError(f"{name}: unknown role {role!r}; use {', '.join(WORKSPACE_ROLES)}")
        if role not in roles:
            roles.append(role)
    return tuple(roles)


def assert_safe_test_database_uri(url: str) -> str:
    """Refuse Postgres URLs whose database name does not end in `_test`.

    The test suite runs drop_all(); pointing TEST_DATABASE_URL at the dev DB
    would wipe it. SQLite (including `:memory:` and temp files) is always allowed.
    """
    from urllib.parse import urlparse

    url = normalize_db_url(url)
    if not url.startswith("postgresql"):
        return url
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://", 1))
    dbname = (parsed.path or "").lstrip("/").split("?")[0]
    if not dbname.endswith("_test"):
        raise RuntimeError(
            f"Refusing Postgres test database {dbname!r}: name must end with '_test' "
            "(got TEST_DATABASE_URL / SQLALCHEMY_DATABASE_URI for TestingConfig)."
        )
    return url

def normalize_db_url(url: str) -> str:
    """Accept postgres:// and postgresql:// URLs and use the psycopg3 driver."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class BaseConfig:
    ENV_NAME = "base"
    DEBUG = False
    TESTING = False
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = normalize_db_url(
        os.environ.get("DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'hello.db')}"))
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    DISPLAY_TZ = os.environ.get("DISPLAY_TZ", "America/Los_Angeles")
    # Which apps under platform_app/apps/ are active: comma list, "all"/unset = every discovered
    # app, "none" = core only. Disabled apps keep their tables (models are always loaded).
    ENABLED_APPS = os.environ.get("ENABLED_APPS")
    # Brand/home link target. Unset => first enabled app manifest's home_endpoint, else "/".
    HOME_ENDPOINT = os.environ.get("HOME_ENDPOINT") or None

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = False
    # Werkzeug scrypt (N=32768, r=8, p=1). check_password_hash still accepts older hashes.
    PASSWORD_HASH_METHOD = "scrypt:32768:8:1"
    CSRF_ENABLED = True
    PASSWORD_RESET_MAX_AGE = env_int("PASSWORD_RESET_MAX_AGE", 3600, min=60, max=60 * 60 * 24 * 30)
    # "invite" (default, every environment): accounts come only from `flask create-user` or an
    # owner's invite (/invite/<token>); /signup answers 404. "open": anyone may sign up.
    SIGNUP_MODE = os.environ.get("SIGNUP_MODE", "invite").strip().lower() or "invite"
    # Largest request body accepted (413 above it), checked before any form or upload is parsed.
    # The biggest upload in any app is a 10 MiB brokerage document.
    MAX_CONTENT_LENGTH = env_int("MAX_CONTENT_LENGTH", 16 * 1024 * 1024, min=1024 * 1024, max=200 * 1024 * 1024)

    # REST API / OpenAPI (flask-smorest). Swagger UI assets are served locally (no CDN).
    API_TITLE = "Hello, DB API"
    API_VERSION = "v1"
    OPENAPI_VERSION = "3.0.3"
    OPENAPI_URL_PREFIX = "/"
    OPENAPI_JSON_PATH = "openapi.json"
    OPENAPI_SWAGGER_UI_PATH = "/docs"
    OPENAPI_SWAGGER_UI_URL = "/_swagger-ui/"
    OPENAPI_SWAGGER_UI_CONFIG = {"persistAuthorization": True, "tryItOutEnabled": True}
    API_SPEC_OPTIONS = {
        "info": {"description": "Starter-template REST API. Authenticate with a session cookie "
                                "or `Authorization: Bearer <token>` (POST /api/v1/auth/token)."},
        # bearerAuth is registered in core.api.init_api, with the declared token scopes listed
        "components": {},
    }

    # Observability
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
    LOG_JSON = _bool("LOG_JSON", True)
    ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL")  # unset => log-only alerts
    # Inbox email digest. Off unless ALERT_EMAIL_DIGEST is true AND a host, From and base URL
    # are set. Nothing is sent when any piece is missing.
    ALERT_EMAIL_DIGEST = _bool("ALERT_EMAIL_DIGEST", False)
    ALERT_EMAIL_SMTP_HOST = os.environ.get("ALERT_EMAIL_SMTP_HOST") or None
    ALERT_EMAIL_SMTP_PORT = env_int("ALERT_EMAIL_SMTP_PORT", 587, min=1, max=65535)
    ALERT_EMAIL_SMTP_USER = os.environ.get("ALERT_EMAIL_SMTP_USER") or None
    ALERT_EMAIL_SMTP_PASSWORD = os.environ.get("ALERT_EMAIL_SMTP_PASSWORD") or None
    ALERT_EMAIL_FROM = os.environ.get("ALERT_EMAIL_FROM") or None
    ALERT_EMAIL_USE_TLS = _bool("ALERT_EMAIL_USE_TLS", True)
    # Public https URL of this site (no trailing slash). Email links are this plus the path.
    ALERT_EMAIL_BASE_URL = os.environ.get("ALERT_EMAIL_BASE_URL") or None

    # Background jobs
    SCHEDULER_ENABLED = _bool("SCHEDULER_ENABLED", False)
    JOB_POLL_SECONDS = env_int("JOB_POLL_SECONDS", 5, min=1, max=3600)
    NIGHTLY_HOUR = env_int("NIGHTLY_HOUR", 2, min=0, max=23)  # in DISPLAY_TZ
    # Where `flask backup` writes when no --dest is given. Unset: backups/ in the code folder.
    BACKUP_DIR = os.environ.get("BACKUP_DIR") or None

    # Data connectors (platform_app/core/connectors). Keys come only from the environment;
    # an unset key leaves that connector "not configured" and the app still starts.
    FRED_API_KEY = os.environ.get("FRED_API_KEY") or None
    EIA_API_KEY = os.environ.get("EIA_API_KEY") or None
    USDA_NASS_API_KEY = os.environ.get("USDA_NASS_API_KEY") or None
    TIINGO_API_KEY = os.environ.get("TIINGO_API_KEY") or None
    BLS_API_KEY = os.environ.get("BLS_API_KEY") or None   # optional: bls works without it (v1)
    # Optional override for the World Bank Pink Sheet monthly workbook URL (no key).
    PINKSHEET_WORKBOOK_URL = os.environ.get("PINKSHEET_WORKBOOK_URL") or None
    # False until the environment opts in, so a process stays offline by default.
    CONNECTOR_ALLOW_NETWORK = _bool("CONNECTOR_ALLOW_NETWORK", False)
    # Optional opportunities research. Default false: findings stay a local extract.
    OPPORTUNITIES_AI_ENABLED = _bool("OPPORTUNITIES_AI_ENABLED", False)
    CONNECTOR_HTTP_TIMEOUT = env_float("CONNECTOR_HTTP_TIMEOUT", 30, min=0.1, max=300)
    CONNECTOR_MAX_RETRIES = env_int("CONNECTOR_MAX_RETRIES", 3, min=0, max=10)
    # Per-connector daily request budgets, shared by every process through the database
    # (table connector_budgets). Unset connectors use their vendor free-tier default
    # (Connector.daily_budget, e.g. tiingo 1000). Example: "tiingo=500,fred=2000,eia=none".
    CONNECTOR_DAILY_BUDGETS = parse_daily_budgets(os.environ.get("CONNECTOR_DAILY_BUDGETS"))
    # Raw response archive (platform_app/core/connectors/archive.py): every connector response,
    # redacted, as gzip JSON under CONNECTOR_RAW_ARCHIVE_DIR (default <instance>/raw_archive).
    CONNECTOR_RAW_ARCHIVE = _bool("CONNECTOR_RAW_ARCHIVE", True)
    CONNECTOR_RAW_ARCHIVE_DIR = os.environ.get("CONNECTOR_RAW_ARCHIVE_DIR") or None
    # Raw archive retention: delete files older than MAX_AGE_DAYS, then the oldest files until the
    # archive fits in MAX_MB (0 turns a limit off). Runs nightly when PRUNE_NIGHTLY is on, or by
    # hand with `flask data prune-archive`.
    CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS = env_float("CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS", 30, min=0, max=36500)
    CONNECTOR_RAW_ARCHIVE_MAX_MB = env_float("CONNECTOR_RAW_ARCHIVE_MAX_MB", 1024, min=0, max=1_000_000)
    CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY = _bool("CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY", True)
    # Short-window rate limits (Connector.rate_limit). "db": one window per connector shared by
    # every process (connector_rate_limits); "memory": per-process windows (N processes may
    # spend N times the limit). The daily budget above is always shared.
    CONNECTOR_RATE_LIMIT_BACKEND = os.environ.get("CONNECTOR_RATE_LIMIT_BACKEND", "db").strip().lower()
    # Shared HTTP response cache (connector_http_cache); TTL comes from each connector's cache_ttl
    CONNECTOR_HTTP_CACHE = _bool("CONNECTOR_HTTP_CACHE", True)
    CONNECTOR_HTTP_CACHE_MAX_BYTES = env_int("CONNECTOR_HTTP_CACHE_MAX_BYTES", 5_000_000, min=1, max=100_000_000)
    # How often the scheduler looks for due series_schedules rows (seconds)
    DATA_SCHEDULE_SECONDS = env_int("DATA_SCHEDULE_SECONDS", 60, min=1, max=86400)

    # Optional MapLibre style URL for Real Estate maps. Unset => table-only fallback (no paid key).
    MAP_STYLE_URL = os.environ.get("MAP_STYLE_URL") or None

    # Land Intelligence (land app, docs/specs/land-view.md): read only snapshot file exported by
    # the box, opened with sqlite3 mode=ro&immutable=1 (never platform.db). ~ is expanded.
    LAND_SNAPSHOT_PATH = os.environ.get("LAND_SNAPSHOT_PATH", "").strip() or "~/platform-data/land/current.sqlite"
    # Workspace roles that may open /land/ (comma list). Others get 403; tokens always do.
    LAND_ALLOWED_ROLES = os.environ.get("LAND_ALLOWED_ROLES", "").strip() or "owner"
    # The one workspace that owns Land Intelligence (its id). Empty: the land app is unconfigured
    # (pages 404, no card, imports 404) even when a snapshot file exists.
    LAND_WORKSPACE_ID = (parse_int(os.environ["LAND_WORKSPACE_ID"], min=1, field="LAND_WORKSPACE_ID")
                         if os.environ.get("LAND_WORKSPACE_ID", "").strip() else None)
    # Map style for land pages only. Empty: land pages use MAP_STYLE_URL like other apps.
    LAND_MAP_STYLE_URL = os.environ.get("LAND_MAP_STYLE_URL", "").strip() or None

    # Ashtanga (ashtanga app, docs/specs/ash1-ashtanga-module.md): the series, sequences and asana library
    # are shared reference content. Off (default): any signed-in user may read them. On: anonymous
    # visitors may too. Private practice data never follows this switch. The content is still draft.
    ASHTANGA_PUBLIC = _bool("ASHTANGA_PUBLIC", False)
    # Where `flask ashtanga fetch-photos` keeps downloaded pose photos (never in git). Empty: instance/ashtanga_photos.
    ASHTANGA_PHOTO_DIR = os.environ.get("ASHTANGA_PHOTO_DIR", "").strip() or None

    # Dev-only seed account (used by `flask seed` outside production)
    DEV_OWNER_EMAIL = os.environ.get("DEV_OWNER_EMAIL", "owner@hello-db.local")
    DEV_OWNER_PASSWORD = os.environ.get("DEV_OWNER_PASSWORD")

    @classmethod
    def validate(cls):
        """Hook for configs that must refuse to start with unsafe settings. Subclasses that
        override it call super().validate()."""
        if cls.SIGNUP_MODE not in ("invite", "open"):
            raise RuntimeError(f"SIGNUP_MODE must be 'invite' or 'open', not {cls.SIGNUP_MODE!r}")
        if cls.CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS < 0 or cls.CONNECTOR_RAW_ARCHIVE_MAX_MB < 0:
            raise RuntimeError("CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS and CONNECTOR_RAW_ARCHIVE_MAX_MB must be "
                               "0 (off) or more")
        try:
            parse_role_list(cls.LAND_ALLOWED_ROLES, name="LAND_ALLOWED_ROLES")
        except ValueError as err:
            raise RuntimeError(str(err)) from None
        if cls.CONNECTOR_RATE_LIMIT_BACKEND not in ("db", "memory"):
            raise RuntimeError("CONNECTOR_RATE_LIMIT_BACKEND must be 'db' or 'memory', "
                               f"not {cls.CONNECTOR_RATE_LIMIT_BACKEND!r}")


class DevelopmentConfig(BaseConfig):
    ENV_NAME = "development"
    DEBUG = True
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-secret-key")
    LOG_JSON = _bool("LOG_JSON", True)
    DEV_OWNER_PASSWORD = os.environ.get("DEV_OWNER_PASSWORD", "BakeryOwner-dev-2026")


class TestingConfig(BaseConfig):
    ENV_NAME = "testing"
    TESTING = True
    SECRET_KEY = "testing-secret"
    # Default in-memory SQLite. Set TEST_DATABASE_URL (see .env.postgres.example) to run on Postgres.
    SQLALCHEMY_DATABASE_URI = normalize_db_url(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    CSRF_ENABLED = False
    SCHEDULER_ENABLED = False
    LOG_JSON = True
    ALERT_WEBHOOK_URL = None
    ALERT_EMAIL_DIGEST = False
    ALERT_EMAIL_SMTP_HOST = None
    ALERT_EMAIL_SMTP_PASSWORD = None
    ALERT_EMAIL_FROM = None
    ALERT_EMAIL_BASE_URL = None
    DEV_OWNER_PASSWORD = "test-owner-pass"
    LAND_SNAPSHOT_PATH = ""   # no snapshot unless a test points this at a tmp file
    LAND_WORKSPACE_ID = None  # tests pin it to the default workspace when they need land
    LAND_MAP_STYLE_URL = None
    ASHTANGA_PUBLIC = False
    ASHTANGA_PHOTO_DIR = None  # tests point this at a tmp_path dir
    # Tests never call real APIs: no key from the environment, and the default HTTP transport
    # refuses to connect. Tests replay recorded responses through a fake transport.
    FRED_API_KEY = None
    EIA_API_KEY = None
    USDA_NASS_API_KEY = None
    TIINGO_API_KEY = None
    BLS_API_KEY = None
    CONNECTOR_ALLOW_NETWORK = False
    OPPORTUNITIES_AI_ENABLED = False
    CONNECTOR_DAILY_BUDGETS = {}   # vendor defaults; tests override per app
    CONNECTOR_RAW_ARCHIVE = False  # tests turn it on with a tmp_path dir
    CONNECTOR_RAW_ARCHIVE_DIR = None
    CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY = False  # never touch instance/ from tests

    @classmethod
    def validate(cls):
        super().validate()
        assert_safe_test_database_uri(cls.SQLALCHEMY_DATABASE_URI)


# Placeholder secrets that ship in this repo or its docs. Staging and production refuse them.
SECRET_KEY_PLACEHOLDERS = frozenset({
    "replace-me", "replace_me", "changeme", "change-me", "change_me", "secret", "your-secret-key",
    "dev-only-insecure-secret-key", "testing-secret",
})
SECRET_KEY_MIN_LENGTH = 32


def check_secret_key(value) -> None:
    """Refuse an empty, placeholder, or short SECRET_KEY (staging, production, DreamHost).

    Whitespace around the key does not count toward the length or hide a placeholder.
    """
    if not value:
        raise RuntimeError("SECRET_KEY must be set in staging/production")
    if value.strip().lower() in SECRET_KEY_PLACEHOLDERS:
        raise RuntimeError("SECRET_KEY is a placeholder; generate a real one")
    if len(value.strip()) < SECRET_KEY_MIN_LENGTH:
        raise RuntimeError(f"SECRET_KEY must be at least {SECRET_KEY_MIN_LENGTH} characters")


class StagingConfig(BaseConfig):
    ENV_NAME = "staging"
    # Secure cookies by default behind https. Set SESSION_COOKIE_SECURE=0 only for a local
    # http check. REMEMBER_COOKIE_SECURE follows the same switch.
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", True)
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    PREFERRED_URL_SCHEME = "https"

    @classmethod
    def validate(cls):
        super().validate()
        check_secret_key(cls.SECRET_KEY)


class ProductionConfig(StagingConfig):
    ENV_NAME = "production"
    DEV_OWNER_PASSWORD = None  # never seed a default password in prod
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", True)
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE


CONFIGS = {
    "development": DevelopmentConfig,
    "dev": DevelopmentConfig,
    "testing": TestingConfig,
    "test": TestingConfig,
    "staging": StagingConfig,
    "production": ProductionConfig,
    "prod": ProductionConfig,
}


def get_config(name: str | None = None):
    name = (name or os.environ.get("APP_ENV", "development")).lower()
    if name not in CONFIGS:
        raise RuntimeError(f"Unknown APP_ENV {name!r}; choose one of {sorted(set(CONFIGS))}")
    return CONFIGS[name]
