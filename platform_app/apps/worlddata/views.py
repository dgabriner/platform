"""World Data pages: thesis list/detail; claims, series links, evidence (W1.3/W1.4)."""
from datetime import datetime, time

from flask import Blueprint, redirect, render_template, request, url_for

from platform_app.apps.worlddata.models.claim import CLAIM_EFFECTS, CLAIM_KINDS, Claim
from platform_app.apps.worlddata.models.evidence import (
    CREDIBILITY_LEVELS, EPISTEMIC_KINDS, EVIDENCE_SOURCE_TYPES, EVIDENCE_STANCES,
    REVIEW_STATUSES, Evidence,
)
from platform_app.apps.worlddata.models.research_question import ResearchQuestion
from platform_app.apps.worlddata.models.thesis_version import ThesisVersion
from platform_app.apps.worlddata.news_intel import cluster_items, suggest_theses
from platform_app.apps.worlddata.versions import snapshot_thesis, thesis_changed
from platform_app.apps.worlddata.models.feed import Feed
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.related_thesis import RELATED_THESIS_ROLES, RelatedThesis
from platform_app.apps.worlddata.models.series_link import SERIES_LINK_ROLES, SeriesLink
from platform_app.apps.worlddata.models.thesis import THESIS_STATUSES, Thesis
from platform_app.core.auth.decorators import current_user_id, requires_role
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_int
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, htmx_redirect, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("worlddata", __name__, url_prefix="/worlddata")


def _status_choices():
    return [(s, s) for s in THESIS_STATUSES]


def _kind_choices():
    return [(k, k) for k in CLAIM_KINDS]


def _effect_choices():
    return [(e, e) for e in CLAIM_EFFECTS]


def _role_choices():
    return [(r, r) for r in SERIES_LINK_ROLES]


def _stance_choices():
    return [(s, s) for s in EVIDENCE_STANCES]


def _epistemic_choices():
    return [(k, k) for k in EPISTEMIC_KINDS]


def _credibility_choices():
    return [(k, k) for k in CREDIBILITY_LEVELS]


def _review_choices():
    return [(k, k) for k in REVIEW_STATUSES]

def _related_role_choices():
    return [(r, r) for r in RELATED_THESIS_ROLES]


def _related_thesis_choices(thesis_id):
    rows = db.session.execute(
        Thesis.scoped().where(Thesis.id != thesis_id).order_by(Thesis.title)).scalars().all()
    return [("", "pick a thesis")] + [(str(t.id), f"{t.domain or '?'}: {t.title}"[:80]) for t in rows]




def _series_choices():
    from platform_app.core.models import Series
    rows = db.session.execute(
        db.select(Series).order_by(Series.source, Series.external_id).limit(200)).scalars()
    return [("", "pick a series")] + [(str(s.id), f"{s.key} - {s.title}"[:80]) for s in rows]


def _claim_choices(thesis_id):
    rows = db.session.execute(
        Claim.scoped().where(Claim.thesis_id == thesis_id)
        .order_by(Claim.sort_order.is_(None), Claim.sort_order, Claim.id)).scalars().all()
    out = [("", "thesis only (no claim)")]
    for c in rows:
        label = f"{c.kind}: {(c.text or '')[:50]}"
        out.append((str(c.id), label))
    return out


def _parse_thesis():
    title = form_str("title", required=True)
    summary = form_str("summary", max_len=8000)
    status = form_str("status") or "active"
    if status not in THESIS_STATUSES:
        raise ValueError("invalid status")
    domain = form_str("domain", max_len=80) or None
    signal = form_str("signal", max_len=40) or None
    confidence = None
    raw_conf = form_str("confidence")
    if raw_conf:
        confidence = parse_int(raw_conf, field="confidence", min=0, max=100)
    next_review_at = parse_date("next_review_at")
    return dict(title=title, summary=summary, status=status, domain=domain, signal=signal,
                confidence=confidence, next_review_at=next_review_at)


def _parse_claim():
    text = form_str("text", required=True, max_len=5000)
    kind = form_str("kind") or "claim"
    if kind not in CLAIM_KINDS:
        raise ValueError("invalid kind")
    expected_effect = form_str("expected_effect") or "watch"
    if expected_effect not in CLAIM_EFFECTS:
        raise ValueError("invalid expected_effect")
    sort_order = optional_int("sort_order")
    return dict(text=text, kind=kind, expected_effect=expected_effect, sort_order=sort_order)


def _parse_series_link(thesis):
    series_id = optional_int("series_id")
    if not series_id:
        raise ValueError("series is required")
    from platform_app.core.models import Series
    if db.session.get(Series, series_id) is None:
        raise ValueError("series not found")
    role = form_str("role") or "context"
    if role not in SERIES_LINK_ROLES:
        raise ValueError("invalid role")
    claim_id = optional_int("claim_id")
    if claim_id is not None:
        claim = Claim.get_scoped_or_404(claim_id, f"Claim {claim_id} not found")
        if claim.thesis_id != thesis.id:
            raise ValueError("claim does not belong to this thesis")
    return dict(series_id=series_id, role=role, claim_id=claim_id)


def _parse_evidence(thesis):
    title = form_str("title", required=True, max_len=300)
    body = form_str("body", max_len=8000)
    stance = form_str("stance") or "neutral"
    if stance not in EVIDENCE_STANCES:
        raise ValueError("invalid stance")
    source_type = form_str("source_type") or "manual"
    if source_type not in EVIDENCE_SOURCE_TYPES:
        raise ValueError("invalid source_type")
    url = form_str("url", max_len=1000) or None
    observed = parse_date("observed_at")
    observed_at = datetime.combine(observed, time.min) if observed else None
    published = parse_date("published_at")
    published_at = datetime.combine(published, time.min) if published else None
    source_name = form_str("source_name", max_len=200) or None
    epistemic_kind = form_str("epistemic_kind") or "interpretation"
    if epistemic_kind not in EPISTEMIC_KINDS:
        raise ValueError("invalid epistemic_kind")
    credibility = form_str("credibility") or "unknown"
    if credibility not in CREDIBILITY_LEVELS:
        raise ValueError("invalid credibility")
    review_status = form_str("review_status") or "accepted"
    if review_status not in REVIEW_STATUSES:
        raise ValueError("invalid review_status")
    review_note = form_str("review_note", max_len=2000)
    claim_id = optional_int("claim_id")
    if claim_id is not None:
        claim = Claim.get_scoped_or_404(claim_id, f"Claim {claim_id} not found")
        if claim.thesis_id != thesis.id:
            raise ValueError("claim does not belong to this thesis")
    return dict(title=title, body=body, stance=stance, source_type=source_type,
                url=url, observed_at=observed_at, published_at=published_at,
                source_name=source_name, epistemic_kind=epistemic_kind,
                credibility=credibility, review_status=review_status,
                review_note=review_note, claim_id=claim_id)



def _parse_related_thesis(thesis):
    to_id = optional_int("to_thesis_id")
    if not to_id:
        raise ValueError("related thesis is required")
    if to_id == thesis.id:
        raise ValueError("cannot relate a thesis to itself")
    other = Thesis.get_scoped_or_404(to_id, f"Thesis {to_id} not found")
    role = form_str("role") or "correlates"
    if role not in RELATED_THESIS_ROLES:
        raise ValueError("invalid role")
    note = form_str("note", max_len=2000) or None
    return dict(to_thesis_id=other.id, role=role, note=note)


def _outgoing_related_counts(thesis_ids):
    """Map thesis id -> count of outgoing RelatedThesis edges (one query, no N+1)."""
    ids = [i for i in thesis_ids if i is not None]
    if not ids:
        return {}
    ws_id = current_workspace_id()
    stmt = (
        db.select(RelatedThesis.from_thesis_id, db.func.count())
        .where(RelatedThesis.from_thesis_id.in_(ids))
        .group_by(RelatedThesis.from_thesis_id)
    )
    if ws_id is None:
        from sqlalchemy import false as sql_false
        stmt = stmt.where(sql_false())
    else:
        stmt = stmt.where(RelatedThesis.workspace_id == ws_id)
    return {tid: n for tid, n in db.session.execute(stmt).all()}


def _group_theses_by_domain(theses):
    """Group theses by domain; named domains A-Z, empty/missing last as (none)."""
    buckets = {}
    named = []
    none_label = "(none)"
    for t in theses:
        key = t.domain if t.domain else none_label
        if key not in buckets:
            buckets[key] = []
            if key != none_label:
                named.append(key)
        buckets[key].append(t)
    named.sort()
    order = named + ([none_label] if none_label in buckets else [])
    return [(d, buckets[d]) for d in order]


@bp.get("/")
@requires_role("viewer")
def home():
    """Macro board: theses grouped by domain with outgoing related counts."""
    status = (request.args.get("status") or "").strip()
    domain = (request.args.get("domain") or "").strip()
    # Domain then title keeps groups stable; null/empty domain sorts last via Python group.
    stmt = Thesis.scoped().order_by(Thesis.domain.asc(), Thesis.title.asc()).limit(200)
    if status in THESIS_STATUSES:
        stmt = stmt.where(Thesis.status == status)
    if domain:
        stmt = stmt.where(Thesis.domain == domain)
    theses = db.session.execute(stmt).scalars().all()
    # SQLite sorts NULL domain first; re-sort so empty domain is last within the page set.
    theses = sorted(
        theses,
        key=lambda t: (0 if t.domain else 1, (t.domain or "").lower(), (t.title or "").lower()),
    )
    all_rows = db.session.execute(Thesis.scoped().order_by(Thesis.domain)).scalars().all()
    domain_opts = sorted({t.domain for t in all_rows if t.domain})
    related_counts = _outgoing_related_counts([t.id for t in theses])
    thesis_groups = _group_theses_by_domain(theses)
    from platform_app.apps.worlddata.dashboard import build_dashboard
    dash = build_dashboard()
    return render_template(
        "worlddata/home.html", theses=theses, thesis_groups=thesis_groups,
        related_counts=related_counts, can_write=require_write(),
        status_choices=_status_choices(), filter_status=status, filter_domain=domain,
        domain_opts=domain_opts, dash=dash)


@bp.get("/theses/<int:item_id>")
@requires_role("viewer")
def thesis_detail(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    claims = db.session.execute(
        Claim.scoped().where(Claim.thesis_id == obj.id)
        .order_by(Claim.sort_order.is_(None), Claim.sort_order, Claim.id)).scalars().all()
    claim_rows = [c for c in claims if c.kind == "claim"]
    falsifiers = [c for c in claims if c.kind == "falsifier"]
    links = db.session.execute(
        SeriesLink.scoped().where(SeriesLink.thesis_id == obj.id)
        .order_by(SeriesLink.id)).scalars().all()
    evidence = db.session.execute(
        Evidence.scoped().where(Evidence.thesis_id == obj.id)
        .order_by(Evidence.observed_at.is_(None), Evidence.observed_at.desc(), Evidence.id.desc())).scalars().all()
    related = db.session.execute(
        RelatedThesis.scoped().where(RelatedThesis.from_thesis_id == obj.id)
        .order_by(RelatedThesis.id)).scalars().all()
    versions = db.session.execute(
        ThesisVersion.scoped().where(ThesisVersion.thesis_id == obj.id)
        .order_by(ThesisVersion.version.desc())).scalars().all()
    questions = db.session.execute(
        ResearchQuestion.scoped().where(ResearchQuestion.thesis_id == obj.id)
        .order_by(ResearchQuestion.id.desc())).scalars().all()
    return render_template(
        "worlddata/thesis_detail.html", thesis=obj, claims=claim_rows, falsifiers=falsifiers,
        series_links=links, evidence=evidence, related_links=related, can_write=require_write(),
        versions=versions, questions=questions,
        kind_choices=_kind_choices(), effect_choices=_effect_choices(),
        role_choices=_role_choices(), related_role_choices=_related_role_choices(),
        stance_choices=_stance_choices(), epistemic_choices=_epistemic_choices(),
        credibility_choices=_credibility_choices(), review_choices=_review_choices(),
        series_choices=_series_choices(), claim_choices=_claim_choices(obj.id),
        related_thesis_choices=_related_thesis_choices(obj.id))


@bp.post("/theses")
@requires_role("member")
def create_thesis():
    try:
        data = _parse_thesis()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.home"))
    obj = Thesis(**data, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added thesis {obj.title}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.id))


@bp.get("/theses/<int:item_id>/edit")
@requires_role("member")
def edit_thesis_form(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    return render_template("worlddata/edit_thesis.html", item=obj, status_choices=_status_choices())


@bp.post("/theses/<int:item_id>/edit")
@requires_role("member")
def edit_thesis(item_id):
    obj = Thesis.get_scoped_or_404(item_id, f"Thesis {item_id} not found")
    try:
        data = _parse_thesis()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_thesis_form", item_id=item_id))
    if thesis_changed(obj, data):
        snapshot_thesis(obj, note="snapshot before edit")
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok(f"Updated {obj.title}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.id))


@bp.post("/theses/<int:thesis_id>/claims")
@requires_role("member")
def create_claim(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_claim()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = Claim(**data, thesis_id=thesis.id, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added {obj.kind}.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.get("/claims/<int:item_id>/edit")
@requires_role("member")
def edit_claim_form(item_id):
    obj = Claim.get_scoped_or_404(item_id, f"Claim {item_id} not found")
    return render_template("worlddata/edit_claim.html", item=obj, kind_choices=_kind_choices(),
                           effect_choices=_effect_choices())


@bp.post("/claims/<int:item_id>/edit")
@requires_role("member")
def edit_claim(item_id):
    obj = Claim.get_scoped_or_404(item_id, f"Claim {item_id} not found")
    try:
        data = _parse_claim()
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_claim_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok("Updated claim.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.thesis_id))


@bp.post("/theses/<int:thesis_id>/series-links")
@requires_role("member")
def create_series_link(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_series_link(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = SeriesLink(**data, thesis_id=thesis.id, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Linked series.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.post("/series-links/<int:item_id>/delete")
@requires_role("member")
def delete_series_link(item_id):
    obj = SeriesLink.get_scoped_or_404(item_id, f"Series link {item_id} not found")
    thesis_id = obj.thesis_id
    db.session.delete(obj)
    db.session.commit()
    flash_ok("Removed series link.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis_id))




@bp.post("/theses/<int:thesis_id>/related")
@requires_role("member")
def create_related_thesis(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_related_thesis(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    existing = db.session.execute(
        RelatedThesis.scoped().where(
            RelatedThesis.from_thesis_id == thesis.id,
            RelatedThesis.to_thesis_id == data["to_thesis_id"],
        ).limit(1)).scalar()
    if existing is not None:
        flash_error("related link already exists for that thesis pair")
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = RelatedThesis(
        **data, from_thesis_id=thesis.id, workspace_id=current_workspace_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Linked related thesis.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.post("/related/<int:item_id>/delete")
@requires_role("member")
def delete_related_thesis(item_id):
    obj = RelatedThesis.get_scoped_or_404(item_id, f"Related thesis {item_id} not found")
    thesis_id = obj.from_thesis_id
    db.session.delete(obj)
    db.session.commit()
    flash_ok("Removed related thesis link.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis_id))

@bp.post("/theses/<int:thesis_id>/evidence")
@requires_role("member")
def create_evidence(thesis_id):
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    try:
        data = _parse_evidence(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))
    obj = Evidence(**data, thesis_id=thesis.id, workspace_id=current_workspace_id(),
                   created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok("Added evidence note.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=thesis.id))


@bp.get("/evidence/<int:item_id>/edit")
@requires_role("member")
def edit_evidence_form(item_id):
    obj = Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")
    return render_template(
        "worlddata/edit_evidence.html", item=obj, stance_choices=_stance_choices(),
        epistemic_choices=_epistemic_choices(), credibility_choices=_credibility_choices(),
        review_choices=_review_choices(),
        claim_choices=_claim_choices(obj.thesis_id))


@bp.post("/evidence/<int:item_id>/edit")
@requires_role("member")
def edit_evidence(item_id):
    obj = Evidence.get_scoped_or_404(item_id, f"Evidence {item_id} not found")
    thesis = Thesis.get_scoped_or_404(obj.thesis_id, f"Thesis {obj.thesis_id} not found")
    try:
        data = _parse_evidence(thesis)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.edit_evidence_form", item_id=item_id))
    for k, v in data.items():
        setattr(obj, k, v)
    db.session.commit()
    flash_ok("Updated evidence.")
    return htmx_redirect(url_for("worlddata.thesis_detail", item_id=obj.thesis_id))


def _thesis_choices():
    rows = db.session.execute(Thesis.scoped().order_by(Thesis.id.desc()).limit(200)).scalars().all()
    return [("", "pick a thesis")] + [(str(t.id), (t.title or "")[:60]) for t in rows]


def _kind_feed_choices():
    from platform_app.apps.worlddata.models.feed import FEED_KINDS
    return [(k, k) for k in FEED_KINDS]


def _attached_evidence_ids_by_url():
    """Map news url -> list of evidence ids already attached in this workspace."""
    rows = db.session.execute(
        Evidence.scoped().where(Evidence.source_type == "news", Evidence.url.isnot(None))
        .limit(2000)).scalars().all()
    out = {}
    for e in rows:
        out.setdefault(e.url, []).append(e.id)
    return out


@bp.get("/news/")
@requires_role("viewer")
def news_inbox():
    """News inbox: list items, attach to thesis/claim with stance (creates evidence)."""
    raw_feed = (request.args.get("feed_id") or "").strip()
    feed_id = int(raw_feed) if raw_feed.isdigit() else None
    query = (request.args.get("q") or "").strip()
    stmt = NewsItem.scoped().order_by(
        NewsItem.published_at.is_(None), NewsItem.published_at.desc(), NewsItem.id.desc()
    ).limit(200)
    if feed_id is not None:
        stmt = stmt.where(NewsItem.feed_id == feed_id)
    items = db.session.execute(stmt).scalars().all()
    if query:
        needle = query.lower()
        items = [i for i in items if needle in (i.title or "").lower()
                 or needle in (i.summary or "").lower()]
    feeds = db.session.execute(Feed.scoped().order_by(Feed.name)).scalars().all()
    feed_opts = [("", "any feed")] + [(str(f.id), f.name) for f in feeds]
    theses = db.session.execute(Thesis.scoped().order_by(Thesis.title).limit(200)).scalars().all()
    claims = db.session.execute(Claim.scoped().limit(2000)).scalars().all()
    claims_by_thesis = {}
    for claim in claims:
        claims_by_thesis.setdefault(claim.thesis_id, []).append(claim)
    suggestions = {item.id: suggest_theses(item, theses, claims_by_thesis) for item in items}
    return render_template(
        "worlddata/news_inbox.html", items=items, can_write=require_write(),
        stance_choices=_stance_choices(), thesis_choices=_thesis_choices(),
        feed_opts=feed_opts, filter_feed_id=str(feed_id) if feed_id else "",
        filter_q=query, clusters=cluster_items(items), suggestions=suggestions,
        attached_by_url=_attached_evidence_ids_by_url())


@bp.post("/news/<int:item_id>/attach")
@requires_role("member")
def attach_news(item_id):
    """Tag stance and attach a news item to a thesis (optional claim) as evidence."""
    item = NewsItem.get_scoped_or_404(item_id, f"News item {item_id} not found")
    thesis_id = optional_int("thesis_id")
    if not thesis_id:
        flash_error("thesis is required")
        return redirect(url_for("worlddata.news_inbox"))
    thesis = Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
    stance = form_str("stance") or "neutral"
    if stance not in EVIDENCE_STANCES:
        flash_error("invalid stance")
        return redirect(url_for("worlddata.news_inbox"))
    claim_id = optional_int("claim_id")
    if claim_id is not None:
        claim = Claim.get_scoped_or_404(claim_id, f"Claim {claim_id} not found")
        if claim.thesis_id != thesis.id:
            flash_error("claim does not belong to this thesis")
            return redirect(url_for("worlddata.news_inbox"))
    title = (item.title or "News")[:300]
    body = item.summary
    url = item.url
    observed = item.published_at or item.fetched_at
    source_name = item.feed.name if item.feed is not None else None
    obj = Evidence(
        workspace_id=current_workspace_id(), thesis_id=thesis.id, claim_id=claim_id,
        source_type="news", title=title, body=body, url=url, stance=stance,
        observed_at=observed, published_at=item.published_at, source_name=source_name,
        epistemic_kind="reported_claim", credibility="unknown", review_status="pending",
        created_by=current_user_id())
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Attached as pending {stance} evidence on {thesis.title}. Review it before treating it as accepted.")
    return htmx_redirect(url_for("worlddata_review.review_queue"))


@bp.get("/news/<int:item_id>/claims")
@requires_role("viewer")
def news_claim_options(item_id):
    """HTMX fragment: claim select options for a chosen thesis (attach form)."""
    NewsItem.get_scoped_or_404(item_id, f"News item {item_id} not found")
    raw = (request.args.get("thesis_id") or "").strip()
    thesis_id = int(raw) if raw.isdigit() else None
    choices = [("", "thesis only (no claim)")]
    if thesis_id is not None:
        Thesis.get_scoped_or_404(thesis_id, f"Thesis {thesis_id} not found")
        choices = _claim_choices(thesis_id)
    return render_template("worlddata/_claim_options.html", claim_choices=choices)


@bp.get("/feeds/")
@requires_role("viewer")
def feeds_list():
    feeds = db.session.execute(Feed.scoped().order_by(Feed.id.desc()).limit(200)).scalars().all()
    return render_template(
        "worlddata/feeds.html", feeds=feeds, can_write=require_write(),
        kind_choices=_kind_feed_choices())


@bp.post("/feeds/")
@requires_role("member")
def create_feed():
    from platform_app.apps.worlddata.models.feed import FEED_KINDS
    from platform_app.core.ui import bool_field
    try:
        name = form_str("name", required=True)
        kind = form_str("kind") or "rss"
        if kind not in FEED_KINDS:
            raise ValueError("invalid kind")
        url = form_str("url", required=True, max_len=1000)
        poll_minutes = optional_int("poll_minutes") or 60
        if poll_minutes < 1:
            raise ValueError("poll_minutes must be >= 1")
        enabled = bool_field("enabled", default=False)  # unchecked checkbox omits the field
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.feeds_list"))
    if kind == "browser_page":
        from platform_app.apps.worlddata.browser import is_allowlisted
        if not is_allowlisted(url):
            flash_error("browser_page URL is not on the allowlist")
            return redirect(url_for("worlddata.feeds_list"))
    obj = Feed(workspace_id=current_workspace_id(), name=name, kind=kind, url=url,
               poll_minutes=poll_minutes, enabled=enabled)
    db.session.add(obj)
    db.session.commit()
    flash_ok(f"Added feed {obj.name}.")
    return htmx_redirect(url_for("worlddata.feeds_list"))


@bp.post("/feeds/<int:item_id>/edit")
@requires_role("member")
def edit_feed(item_id):
    from platform_app.core.ui import bool_field
    obj = Feed.get_scoped_or_404(item_id, f"Feed {item_id} not found")
    try:
        name = form_str("name", required=True)
        poll_minutes = optional_int("poll_minutes") or obj.poll_minutes
        if poll_minutes < 1:
            raise ValueError("poll_minutes must be >= 1")
        enabled = bool_field("enabled", default=False)
    except (ValueError, TypeError) as exc:
        flash_error(str(exc))
        return redirect(url_for("worlddata.feeds_list"))
    obj.name = name
    obj.poll_minutes = poll_minutes
    obj.enabled = enabled
    db.session.commit()
    flash_ok(f"Updated {obj.name}.")
    return htmx_redirect(url_for("worlddata.feeds_list"))


@bp.post("/feeds/<int:item_id>/poll")
@requires_role("member")
def poll_feed_ui(item_id):
    from platform_app.apps.worlddata.rss import ingest_feed
    obj = Feed.get_scoped_or_404(item_id, f"Feed {item_id} not found")
    out = ingest_feed(obj, commit=True)
    if out.get("error"):
        flash_error(out["error"])
    else:
        flash_ok(f"Polled {obj.name}: added {out.get('added', 0)}.")
    return htmx_redirect(url_for("worlddata.feeds_list"))
