"""Opportunity background jobs. Ingest respects network-off. Research never submits."""
import logging

from platform_app.core.jobs import job

log = logging.getLogger("platform.apps.opportunities.jobs")


@job("poll_opportunity_sources")
def poll_opportunity_sources(source_id: int | None = None, trigger: str = "job"):
    from platform_app.apps.opportunities.ingest import ingest_source, poll_due_sources
    from platform_app.apps.opportunities.models.source import Source
    from platform_app.core.extensions import db

    if source_id is not None:
        source = db.session.get(Source, source_id)
        if source is None:
            return {"skipped": "source not found", "trigger": trigger}
        out = ingest_source(source, commit=True, force=True)
        out["trigger"] = trigger
        log.info("opportunity source polled", extra=out)
        return out
    out = poll_due_sources()
    out["trigger"] = trigger
    log.info("opportunity sources polled", extra=out)
    return out


@job("research_opportunity")
def research_opportunity_job(opportunity_id: int, trigger: str = "job"):
    from platform_app.apps.opportunities.models.opportunity import Opportunity
    from platform_app.apps.opportunities.research import research_opportunity
    from platform_app.core.extensions import db

    row = db.session.get(Opportunity, opportunity_id)
    if row is None:
        return {"skipped": "opportunity not found", "trigger": trigger}
    out = research_opportunity(row, commit=True)
    out["trigger"] = trigger
    return out
