"""Read queries for the Ashtanga pages. Every function is read only and returns plain rows or
small dicts, so the views stay thin and the same code runs on SQLite and Postgres."""
from sqlalchemy.orm import selectinload

from platform_app.apps.ashtanga.content import fold, loosen
from platform_app.apps.ashtanga.models import AshPose, AshPosition, AshSection, AshSeries
from platform_app.core.extensions import db

LIBRARY_LIMIT = 400
ESCAPE = "\\"


def _like(token: str) -> str:
    for ch in (ESCAPE, "%", "_"):
        token = token.replace(ch, ESCAPE + ch)
    return f"%{token}%"


def series_summaries():
    """Each series with its section, step and distinct pose counts, in series order."""
    counts = {
        row.series_id: row for row in db.session.execute(
            db.select(
                AshSection.series_id,
                db.func.count(db.distinct(AshSection.id)).label("sections"),
                db.func.count(AshPosition.id).label("steps"),
                db.func.count(db.distinct(AshPosition.pose_id)).label("poses"),
            ).select_from(AshSection)
            .outerjoin(AshPosition, AshPosition.section_id == AshSection.id)
            .group_by(AshSection.series_id))
    }
    out = []
    for series in db.session.scalars(db.select(AshSeries).order_by(AshSeries.sort_order, AshSeries.id)):
        c = counts.get(series.id)
        out.append({"series": series, "sections": c.sections if c else 0,
                    "steps": c.steps if c else 0, "poses": c.poses if c else 0})
    return out


def preview_poses(series_id, limit=6):
    """A few distinct poses for a series card's picture strip, taken from the series' longest
    section (its main sequence) so each series looks like itself, not like the shared sun
    salutations every series starts with."""
    main = db.session.execute(
        db.select(AshSection.id).join(AshPosition, AshPosition.section_id == AshSection.id)
        .where(AshSection.series_id == series_id).group_by(AshSection.id)
        .order_by(db.func.count(AshPosition.id).desc(), AshSection.sort_order).limit(1)).scalar()
    if main is None:
        return []
    rows = db.session.scalars(
        db.select(AshPosition).where(AshPosition.section_id == main).order_by(AshPosition.sort_order)
        .options(selectinload(AshPosition.pose).selectinload(AshPose.asset)))
    seen, poses = set(), []
    for position in rows:
        if position.pose_id in seen:
            continue
        seen.add(position.pose_id)
        poses.append(position.pose)
        if len(poses) >= limit:
            break
    return poses


def get_series(slug):
    """A series with sections and ordered positions (poses and illustrations loaded), or None."""
    return db.session.scalars(
        db.select(AshSeries).where(AshSeries.slug == slug).options(
            selectinload(AshSeries.sections).selectinload(AshSection.positions)
            .selectinload(AshPosition.pose).options(selectinload(AshPose.asset), selectinload(AshPose.photos),
                                                    selectinload(AshPose.detail)))).first()


def pose_count():
    return db.session.scalar(db.select(db.func.count(AshPose.id))) or 0


def library(q="", series_slug=None):
    """Poses matching `q` (every word must match the Sanskrit or English name, ignoring accents
    and common transliteration variants) and, optionally, used by one series.
    Returns (rows, total) where rows are dicts {pose, series}, best matches first, then A to Z."""
    stmt = db.select(AshPose).options(selectinload(AshPose.asset))
    tokens = fold(q).split()[:6]
    for token in tokens:
        loose = loosen(token)
        clause = AshPose.search_text.like(_like(token), escape=ESCAPE)
        if loose:
            clause = db.or_(clause, AshPose.search_loose.like(_like(loose), escape=ESCAPE))
        stmt = stmt.where(clause)
    if series_slug:
        stmt = stmt.where(AshPose.id.in_(
            db.select(AshPosition.pose_id).join(AshSection).join(AshSeries).where(AshSeries.slug == series_slug)))
    poses = list(db.session.scalars(stmt))
    total = len(poses)

    query = " ".join(tokens)

    def rank(pose):
        names = (fold(pose.sanskrit_name), fold(pose.english_name))
        if query and query in names:
            score = 0
        elif query and any(n.startswith(query) for n in names):
            score = 1
        elif query and any(query in n for n in names):
            score = 2
        else:
            score = 3 if query else 0
        return (score, fold(pose.sanskrit_name), pose.id)

    poses.sort(key=rank)
    poses = poses[:LIBRARY_LIMIT]
    used = series_by_pose([p.id for p in poses])
    groups = groups_by_pose([p.id for p in poses])
    return [{"pose": p, "series": used.get(p.id, []), "groups": groups.get(p.id, [])} for p in poses], total


def series_by_pose(pose_ids):
    """{pose_id: [AshSeries, ...]} in series order, for the chips on library cards."""
    if not pose_ids:
        return {}
    rows = db.session.execute(
        db.select(AshPosition.pose_id, AshSeries).join(AshSection, AshPosition.section_id == AshSection.id)
        .join(AshSeries, AshSection.series_id == AshSeries.id)
        .where(AshPosition.pose_id.in_(pose_ids)).distinct()
        .order_by(AshSeries.sort_order, AshSeries.id))
    out = {}
    for pose_id, series in rows:
        out.setdefault(pose_id, []).append(series)
    return out


def groups_by_pose(pose_ids):
    """{pose_id: [section name, ...]} distinct and in practice order (Standing Sequence, Finishing
    Sequence ...), for the group line on library tiles."""
    if not pose_ids:
        return {}
    rows = db.session.execute(
        db.select(AshPosition.pose_id, AshSection.name)
        .join(AshSection, AshPosition.section_id == AshSection.id)
        .join(AshSeries, AshSection.series_id == AshSeries.id)
        .where(AshPosition.pose_id.in_(pose_ids))
        .order_by(AshSeries.sort_order, AshSection.sort_order))
    out = {}
    for pose_id, name in rows:
        names = out.setdefault(pose_id, [])
        if name not in names:
            names.append(name)
    return out


def get_pose(slug):
    return db.session.scalars(
        db.select(AshPose).where(AshPose.slug == slug).options(
            selectinload(AshPose.asset), selectinload(AshPose.photos), selectinload(AshPose.detail))).first()


def poses_by_slug(slugs):
    """{slug: pose} for the slugs that exist (used to link preparatory poses)."""
    slugs = [s for s in slugs if s]
    if not slugs:
        return {}
    return {p.slug: p for p in db.session.scalars(db.select(AshPose).where(AshPose.slug.in_(slugs)))}


def appearances(pose):
    """Every step that uses this pose, in series, section and step order, each with the steps
    before and after it in its section: [{series, section, position, previous, next, total}]."""
    rows = db.session.scalars(
        db.select(AshPosition).join(AshSection).join(AshSeries).where(AshPosition.pose_id == pose.id)
        .order_by(AshSeries.sort_order, AshSection.sort_order, AshPosition.sort_order)
        .options(selectinload(AshPosition.section).selectinload(AshSection.series))).all()
    section_ids = {p.section_id for p in rows}
    by_section = {}
    if section_ids:
        for other in db.session.scalars(
                db.select(AshPosition).where(AshPosition.section_id.in_(section_ids))
                .order_by(AshPosition.section_id, AshPosition.sort_order)
                .options(selectinload(AshPosition.pose))):
            by_section.setdefault(other.section_id, {})[other.sort_order] = other
    out = []
    for position in rows:
        steps = by_section.get(position.section_id, {})
        out.append({"series": position.section.series, "section": position.section, "position": position,
                    "previous": steps.get(position.sort_order - 1), "next": steps.get(position.sort_order + 1),
                    "total": len(steps)})
    return out
