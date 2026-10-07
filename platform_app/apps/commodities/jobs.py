"""Commodities background jobs."""
import logging

from platform_app.core.jobs import job

log = logging.getLogger("platform.apps.commodities.jobs")


@job("commodities_weekly_summary")
def commodities_weekly_summary(workspace_id: int | None = None, trigger: str = "job"):
    """Build the deterministic weekly movers summary for one workspace (or the default).

    No LLM. Result is returned to the job log; the /commodities/weekly page reads it live.
    """
    from platform_app.apps.commodities.weekly import summarize_weekly
    from platform_app.core.workspaces import ensure_default_workspace

    if workspace_id is None:
        workspace_id = ensure_default_workspace().id
    out = summarize_weekly(workspace_id)
    log.info("commodities weekly summary", extra={
        "workspace_id": workspace_id, "movers": len(out.get("movers") or []),
        "alerts": len(out.get("alerts_fired") or []), "trigger": trigger,
        "summary_source": out.get("summary_source"),
    })
    return {
        "workspace_id": workspace_id,
        "as_of": out["as_of"],
        "movers": len(out.get("movers") or []),
        "alerts_fired": len(out.get("alerts_fired") or []),
        "summary_source": out["summary_source"],
        "trigger": trigger,
        "ai_deferred": out.get("ai_deferred", True),
    }
