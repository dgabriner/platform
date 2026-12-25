"""Agent assignments may only name a small set of reviewable actions."""

SAFE_ACTIONS = (
    "read_task",
    "read_project",
    "draft_note",
    "propose_task_update",
    "attach_artifact",
)
FORBIDDEN_MARKERS = (
    "spend", "pay", "purchase", "payment", "wire",
    "production", "deploy", "prod ",
    "email", "sms", "contact", "webhook", "call vendor",
    "other workspace", "unrestricted", "all actions", "*",
)


def normalize_actions(raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        return ",".join(SAFE_ACTIONS)
    lowered = text.lower()
    for marker in FORBIDDEN_MARKERS:
        if marker in lowered:
            raise ValueError(f"allowed actions cannot include {marker.strip()!r}")
    return text[:5000]


def assert_safe_assignment(data: dict) -> dict:
    data = dict(data)
    if "allowed_actions" in data:
        data["allowed_actions"] = normalize_actions(data.get("allowed_actions"))
    if data.get("status") == "running":
        # Internal workflow only: a run is recorded, never started by this app.
        data["status"] = "assigned"
    return data
