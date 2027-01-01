"""Optional research jobs. Findings stay pending until a person reviews them.

AI is off unless OPPORTUNITIES_AI_ENABLED is true. Even then this module does not call a
provider: it records a local structured extract. Untrusted text is treated as data.
Nothing is submitted and no authoritative field changes without a later human apply.
"""
from datetime import date

from flask import current_app

from platform_app.apps.opportunities.models.finding import Finding
from platform_app.apps.opportunities.qualify import load_weights, score_opportunity
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

MAX_FINDINGS = 8
APPLY_FIELDS = frozenset({
    "eligibility", "organization", "geography", "deadline", "amount_min", "amount_max",
    "matching_funds", "cycle",
})


def ai_enabled() -> bool:
    return bool(current_app.config.get("OPPORTUNITIES_AI_ENABLED", False))


def research_opportunity(row, *, commit=True) -> dict:
    """Create pending findings from stored fields. Does not change the opportunity."""
    scored = score_opportunity(row, weights=load_weights(row.workspace_id))
    findings = []
    citation = row.source_url if row.source_url else None
    today = date.today()

    def add(title, body, confidence, field=None, value=None):
        if len(findings) >= MAX_FINDINGS:
            return
        item = Finding(
            workspace_id=row.workspace_id,
            opportunity_id=row.id,
            source_id=row.source_id,
            title=title[:200],
            body=body[:5000],
            citation=citation,
            confidence=confidence,
            as_of=today,
            review_status="pending",
            provider="local-ai-optional" if ai_enabled() else "local",
            proposed_field=field,
            proposed_value=None if value is None else str(value)[:2000],
        )
        db.session.add(item)
        findings.append(item)

    add(
        "Eligibility still needs a human check",
        f"Stored eligibility is {row.eligibility or 'unknown'}. "
        "Confirm against the source notice before treating this as authoritative.",
        "medium" if row.eligibility and row.eligibility != "unknown" else "low",
        "eligibility",
        row.eligibility or "unknown",
    )
    if row.deadline:
        add("Deadline recorded", f"Stored deadline is {row.deadline.isoformat()}.", "medium")
    else:
        add("Deadline missing", "No deadline is stored. Ask the source or the notice.", "low")
    if row.amount_max or row.amount_min:
        add(
            "Amount range recorded",
            f"Stored range is {row.amount_min} to {row.amount_max}.",
            "medium",
        )
    for question in scored["questions"][:4]:
        add("Question to resolve", question, "low")
    if (row.notes or "").strip():
        excerpt = " ".join((row.notes or "").split())[:400]
        add("Notes excerpt treated as untrusted data", excerpt, "low")
    if commit:
        db.session.commit()
    return {
        "opportunity_id": row.id,
        "findings": len(findings),
        "ai_enabled": ai_enabled(),
        "review_required": True,
        "changed_record": False,
        "ran_at": utcnow().isoformat(),
    }


def review_finding(finding, decision):
    if decision not in {"accepted", "rejected"}:
        raise ValueError("review decision must be accepted or rejected")
    finding.review_status = decision
    return finding


def apply_finding(finding, row):
    """Copy one accepted proposed field onto the opportunity. Never submits."""
    if finding.review_status != "accepted":
        raise ValueError("finding must be accepted before it can change the opportunity")
    if finding.opportunity_id != row.id:
        raise ValueError("finding does not belong to this opportunity")
    field = finding.proposed_field
    if field not in APPLY_FIELDS or finding.proposed_value in (None, ""):
        raise ValueError("finding has no applyable field")
    value = finding.proposed_value
    if field in {"amount_min", "amount_max", "matching_funds"}:
        from platform_app.apps.opportunities.rules import check_amounts, check_score
        if field == "matching_funds":
            value = check_amounts(value, None)[0]
        else:
            value = check_amounts(value, None)[0]
        del check_score
    elif field == "deadline":
        value = date.fromisoformat(value)
    setattr(row, field, value)
    return row
