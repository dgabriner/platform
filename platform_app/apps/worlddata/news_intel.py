"""News clustering and thesis suggestions. Articles stay untrusted until review."""
from __future__ import annotations

import re

from platform_app.apps.worlddata.research_jobs import tokens

_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
    "says", "said", "will", "have", "has", "are", "was", "were",
}


def cluster_key(title: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if w not in _STOP]
    return " ".join(words[:6]) or (title or "").strip().lower()


def cluster_items(items) -> list[dict]:
    """Group news items that share a cluster key. Order follows first appearance."""
    groups = []
    index = {}
    for item in items:
        key = cluster_key(getattr(item, "title", "") or "")
        if key not in index:
            index[key] = len(groups)
            groups.append({"key": key, "items": [item]})
        else:
            groups[index[key]]["items"].append(item)
    return groups


def suggest_theses(item, theses, claims_by_thesis, *, limit: int = 3) -> list[dict]:
    """Score theses by token overlap with title and summary. Suggestion only."""
    blob = f"{getattr(item, 'title', '')} {getattr(item, 'summary', '')}"
    item_tokens = tokens(blob)
    scored = []
    for thesis in theses:
        bag = tokens(f"{thesis.title} {thesis.summary or ''} {thesis.domain or ''}")
        for claim in claims_by_thesis.get(thesis.id, []):
            bag |= tokens(claim.text)
        overlap = item_tokens & bag
        if not overlap:
            continue
        scored.append({
            "thesis_id": thesis.id,
            "title": thesis.title,
            "score": len(overlap),
            "matched": sorted(overlap)[:8],
        })
    scored.sort(key=lambda r: (-r["score"], r["title"]))
    return scored[:limit]
