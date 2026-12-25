"""Thesis version snapshots and confidence history."""
from platform_app.apps.worlddata.models.thesis_version import ThesisVersion
from platform_app.core.auth.decorators import current_user_id
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id


def snapshot_thesis(thesis, *, note: str | None = None) -> ThesisVersion:
    last = db.session.execute(
        ThesisVersion.scoped().where(ThesisVersion.thesis_id == thesis.id)
        .order_by(ThesisVersion.version.desc()).limit(1)
    ).scalar()
    version = 1 if last is None else last.version + 1
    row = ThesisVersion(
        workspace_id=current_workspace_id() or thesis.workspace_id,
        thesis_id=thesis.id,
        version=version,
        title=thesis.title,
        summary=thesis.summary,
        status=thesis.status,
        domain=thesis.domain,
        signal=thesis.signal,
        confidence=thesis.confidence,
        note=note,
        created_by=current_user_id(),
    )
    db.session.add(row)
    return row


def thesis_changed(thesis, data: dict) -> bool:
    keys = ("title", "summary", "status", "domain", "signal", "confidence", "next_review_at")
    for key in keys:
        if key in data and getattr(thesis, key) != data[key]:
            return True
    return False
