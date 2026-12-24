"""Transparent opportunity ranking. Probability is used only when a person entered it."""
from datetime import date

from platform_app.apps.opportunities.models.score_weight import WEIGHT_FIELDS, ScoreWeight
from platform_app.apps.opportunities.rules import GRANT_KINDS, LOAN_KINDS
from platform_app.core.extensions import db

DEFAULT_WEIGHTS = {
    "economic_benefit": 1.0,
    "eligibility": 1.2,
    "strategic_relevance": 1.0,
    "complexity": 0.8,
    "deadline_urgency": 1.0,
    "matching_funds": 0.8,
    "probability": 1.0,
    "time_to_benefit": 0.7,
    "ongoing_obligations": 0.6,
    "capacity": 0.7,
}

QUESTIONS = {
    "economic_benefit": "What is the expected economic benefit, or the award or price range?",
    "eligibility": "Are you confirmed eligible, potentially eligible, or ineligible?",
    "strategic_relevance": "How relevant is this to the farm, bakery, consulting or career plan (0 to 100)?",
    "complexity": "How hard is the application, from 0 (simple) to 100 (very complex)?",
    "deadline_urgency": "What is the application deadline?",
    "matching_funds": "How much matching funds would this require?",
    "probability": "Enter your own probability of success estimate (0 to 100). The app will not invent one.",
    "time_to_benefit": "How many days until the benefit would arrive?",
    "ongoing_obligations": "What ongoing reporting, matching or operating obligations would remain?",
    "capacity": "Does the organization have the capacity to pursue and carry this out?",
}


def _benefit_score(row):
    amount = row.economic_benefit
    if amount is None:
        amount = row.amount_max if row.amount_max is not None else row.amount_min
    if amount is None:
        return None, "No amount or economic benefit is recorded."
    if amount <= 0:
        return 0.0, "Recorded benefit is zero."
    if amount < 5000:
        score = 20.0
    elif amount < 25000:
        score = 40.0
    elif amount < 100000:
        score = 60.0
    elif amount < 500000:
        score = 80.0
    else:
        score = 100.0
    return score, f"Benefit basis {amount:g} maps to {score:g}."


def _eligibility_score(row):
    mapping = {
        "confirmed": (100.0, "Eligibility is confirmed."),
        "potentially_eligible": (60.0, "Eligibility is only potential."),
        "unknown": (30.0, "Eligibility is unknown."),
        "ineligible": (0.0, "Marked ineligible."),
    }
    return mapping.get(row.eligibility or "unknown", mapping["unknown"])


def _deadline_score(row, today):
    if row.deadline is None:
        return None, "No deadline is recorded."
    days = (row.deadline - today).days
    if days < 0:
        return 0.0, "The deadline has passed."
    if days <= 7:
        return 100.0, f"Due in {days} days."
    if days <= 30:
        return 70.0, f"Due in {days} days."
    if days <= 90:
        return 40.0, f"Due in {days} days."
    return 20.0, f"Due in {days} days."


def _match_score(row):
    if row.matching_funds is None:
        return None, "Matching funds are not recorded."
    if row.matching_funds <= 0:
        return 100.0, "No matching funds required."
    basis = row.amount_max or row.amount_min or row.economic_benefit
    if not basis:
        return 50.0, f"Matching funds {row.matching_funds:g} with no award basis."
    ratio = row.matching_funds / basis
    score = max(0.0, 100.0 - min(ratio, 1.0) * 100.0)
    return score, f"Match {row.matching_funds:g} is {ratio:.0%} of the benefit basis."


def _time_score(row):
    days = row.time_to_benefit_days
    if days is None:
        return None, "Time to receive benefits is not recorded."
    if days <= 30:
        return 100.0, f"Benefit in {days} days."
    if days <= 90:
        return 70.0, f"Benefit in {days} days."
    if days <= 365:
        return 40.0, f"Benefit in {days} days."
    return 20.0, f"Benefit in {days} days."


def load_weights(workspace_id):
    """Return saved workspace weights, or None to use the defaults."""
    if workspace_id is None:
        return None
    row = db.session.execute(
        db.select(ScoreWeight).where(ScoreWeight.workspace_id == workspace_id).limit(1)
    ).scalar_one_or_none()
    return None if row is None else row.as_dict()


def score_opportunity(row, weights=None, today=None):
    """Return total, component scores, explanations and questions. Never invents probability."""
    today = today or date.today()
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    components = {}
    explanations = []
    questions = []

    benefit, why = _benefit_score(row)
    components["economic_benefit"] = benefit
    explanations.append(("economic_benefit", why))

    elig, why = _eligibility_score(row)
    components["eligibility"] = elig
    explanations.append(("eligibility", why))

    if row.strategic_relevance is None:
        components["strategic_relevance"] = None
        explanations.append(("strategic_relevance", "Strategic relevance is not recorded."))
    else:
        components["strategic_relevance"] = row.strategic_relevance
        explanations.append(("strategic_relevance", f"User relevance {row.strategic_relevance:g}."))

    if row.complexity is None:
        components["complexity"] = None
        explanations.append(("complexity", "Application complexity is not recorded."))
    else:
        components["complexity"] = max(0.0, 100.0 - row.complexity)
        explanations.append(("complexity", f"Complexity {row.complexity:g} inverted to ease of pursuit."))

    urg, why = _deadline_score(row, today)
    components["deadline_urgency"] = urg
    explanations.append(("deadline_urgency", why))

    match, why = _match_score(row)
    components["matching_funds"] = match
    explanations.append(("matching_funds", why))

    if row.probability is None:
        components["probability"] = None
        explanations.append(("probability", "No user-entered probability of success."))
    else:
        components["probability"] = row.probability
        explanations.append(("probability", f"User-entered probability {row.probability:g}."))

    tscore, why = _time_score(row)
    components["time_to_benefit"] = tscore
    explanations.append(("time_to_benefit", why))

    if not (row.ongoing_obligations or "").strip():
        components["ongoing_obligations"] = None
        explanations.append(("ongoing_obligations", "Ongoing obligations are not recorded."))
    else:
        components["ongoing_obligations"] = 40.0
        explanations.append(("ongoing_obligations", "Ongoing obligations are recorded, so the score is reduced."))

    if not (row.capacity_required or "").strip():
        components["capacity"] = None
        explanations.append(("capacity", "Required organizational capacity is not recorded."))
    else:
        components["capacity"] = 50.0
        explanations.append(("capacity", "Capacity needs are recorded and still need a human check."))

    weighted = 0.0
    weight_sum = 0.0
    for name in WEIGHT_FIELDS:
        value = components[name]
        if value is None:
            questions.append(QUESTIONS[name])
            continue
        weight = weights.get(name, DEFAULT_WEIGHTS[name])
        weighted += value * weight
        weight_sum += weight
    total = round(weighted / weight_sum, 2) if weight_sum else None
    repayable = bool(row.repayable) or row.kind in LOAN_KINDS
    award_like = row.kind in GRANT_KINDS and not repayable
    return {
        "total": total,
        "components": components,
        "explanations": explanations,
        "questions": questions,
        "eligibility": row.eligibility or "unknown",
        "repayable": repayable,
        "award_like": award_like,
        "weights": {name: weights.get(name, DEFAULT_WEIGHTS[name]) for name in WEIGHT_FIELDS},
    }
