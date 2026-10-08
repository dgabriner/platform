"""Real Estate background job (C7): deliver change alerts to the in-app inbox."""
from platform_app.core.jobs import job


@job("realestate_change_alerts")
def realestate_change_alerts(trigger: str = "job"):
    """Notify workspace members of pending price drops, status changes and new watch-area
    matches (changes.notify_pending_changes). Safe to run any time; idempotent."""
    from platform_app.apps.realestate.changes import notify_pending_changes
    out = notify_pending_changes()
    out["trigger"] = trigger
    return out
