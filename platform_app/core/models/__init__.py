"""Core models (users, counters, jobs, series, watchlists, alerts). Every module in this package is imported automatically.
App models live in platform_app/apps/<app>/models/ and are loaded by core.registry.load_models()."""
import importlib
import pkgutil

from platform_app.core.extensions import db  # noqa: F401

for _m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    if not _m.name.startswith("_"):
        importlib.import_module(f"{__name__}.{_m.name}")

from platform_app.core.models.counter import Counter  # noqa: E402,F401
from platform_app.core.models.user import User, ROLES  # noqa: E402,F401
from platform_app.core.models.job import Job, JOB_STATUSES  # noqa: E402,F401
from platform_app.core.models.workspace import (  # noqa: E402,F401
    DEFAULT_WORKSPACE_SLUG, WORKSPACE_ROLES, Membership, Workspace, WorkspaceScoped,
)
from platform_app.core.models.invite import Invite  # noqa: E402,F401
from platform_app.core.models.api_token import ApiToken, ServiceAccount  # noqa: E402,F401
from platform_app.core.models.series import (  # noqa: E402,F401
    INGEST_STATUSES, IngestRun, Observation, Series, SeriesSchedule,
)
from platform_app.core.models.connector_budget import ConnectorBudget  # noqa: E402,F401
from platform_app.core.models.connector_state import ConnectorRateLimit, HttpCacheEntry  # noqa: E402,F401
from platform_app.core.models.watchlist import Watchlist, WatchlistItem  # noqa: E402,F401
from platform_app.core.models.alert import (  # noqa: E402,F401
    ALERT_KINDS, SUBJECT_KINDS, AlertEvent, AlertRule, Notification, SubjectAlertEvent, SubjectAlertRule,
)
