"""Ashtanga pages, all under /ashtanga/:

    /                          home: series cards, search, the draft notice
    /series/<slug>             one series: sections with ordered pose cards
    /series/<slug>/<section>   one section as a guided, ordered walk through its steps
    /poses                     the Asana Library (?q= Sanskrit or English name, ?series=)
    /poses/<slug>              one pose: names, illustration, where it appears
    /assets/<key>.svg          an illustration (access checked, unlike a static path)
    /photos/<id>               a downloaded, freely licensed pose photo (access checked)
    /about                     what this content is and is not

Reference pages use `reference_access`; see access.py for how that differs from the private
practice data that comes later. Nothing here writes.
"""
import os

from sqlalchemy.exc import SQLAlchemyError
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from platform_app.apps.ashtanga import access, content, extras, present, queries
from platform_app.apps.ashtanga.content import ASSET_KEY_RE, ASSETS_DIR
from platform_app.apps.ashtanga.models import AshAsset, AshPosePhoto
from platform_app.core.extensions import db

bp = Blueprint("ashtanga", __name__, url_prefix="/ashtanga",
               static_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"),
               static_url_path="/static")

ASSET_MAX_AGE = 86400
SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def _pose_image(pose):
    asset = getattr(pose, "asset", None)
    if asset is None:
        return None
    return url_for("ashtanga.asset", key=asset.key, v=asset.sha256[:10])


def _pose_photos(pose):
    """Photos of a pose that are stored on this host and not hidden, best first."""
    return [p for p in getattr(pose, "shown_photos", []) if extras.photo_path(p)]


def _photo_url(photo):
    return url_for("ashtanga.photo", photo_id=photo.id, v=(photo.sha256 or "")[:10])


@bp.record_once
def _template_globals(state):
    """Helpers as Jinja globals, so the imported macros in _macros.html can call them too."""
    state.app.jinja_env.globals.update(
        ash_pose_image=_pose_image, ash_step_chips=present.step_chips, ash_review_label=present.review_label,
        ash_pose_alt=present.pose_alt, ash_plural=present.plural, ash_short_series=present.short_series_name,
        ash_pose_photos=_pose_photos, ash_photo_url=_photo_url, ash_photo_credit=present.photo_credit,
        ash_drishti=present.drishti, ash_match_label=present.match_label)


@bp.context_processor
def _flags():
    return {"ash_public": access.public_reference()}


@bp.after_request
def _headers(resp):
    # The content is a draft: keep search engines out even when ASHTANGA_PUBLIC opens the pages.
    resp.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    resp.headers.setdefault("Cache-Control", "private, no-store")  # pages differ per visitor (nav)
    return resp


@bp.get("/")
@access.reference_access
def home():
    summaries = queries.series_summaries()
    for item in summaries:
        item["preview"] = queries.preview_poses(item["series"].id)
    can_load = bool(current_user.is_authenticated and current_user.is_platform_owner)
    return render_template("ashtanga/home.html", summaries=summaries, pose_total=queries.pose_count(),
                           can_load=can_load)


@bp.post("/load")
def load_content():
    """Platform owner only: load the packaged draft content (what `flask ashtanga load` does), for a
    host where nobody has a shell. Insert only and safe to repeat; existing rows are never changed."""
    if not current_user.is_authenticated:
        return access.login_manager.unauthorized()
    if not current_user.is_platform_owner:
        abort(403, description="Only the platform owner can load Ashtanga content.")
    try:
        counts = content.load_seed()
        counts.update(extras.load_extras())
        db.session.commit()
    except (content.SeedError, SQLAlchemyError) as exc:  # a bad seed, or a second load racing this one
        db.session.rollback()
        flash(str(exc) if isinstance(exc, content.SeedError) else "Could not load the content. Reload the page and try again.", "error")
        return redirect(url_for("ashtanga.home"))
    created = sum(c["created"] for c in counts.values())
    flash(f"Loaded the draft content: {created} new rows." if created else "The content was already loaded.", "success")
    return redirect(url_for("ashtanga.home"))


@bp.get("/series/<slug>")
@access.reference_access
def series(slug):
    row = queries.get_series(slug)
    if row is None:
        abort(404)
    steps = sum(len(s.positions) for s in row.sections)
    distinct = len({p.pose_id for s in row.sections for p in s.positions})
    return render_template("ashtanga/series.html", series=row, steps=steps, distinct=distinct)


@bp.get("/series/<slug>/<section_slug>")
@access.reference_access
def section(slug, section_slug):
    row = queries.get_series(slug)
    if row is None:
        abort(404)
    sections = list(row.sections)
    index = next((i for i, s in enumerate(sections) if s.slug == section_slug), None)
    if index is None:
        abort(404)
    return render_template("ashtanga/section.html", series=row, section=sections[index], sections=sections,
                           previous=sections[index - 1] if index else None,
                           following=sections[index + 1] if index + 1 < len(sections) else None)


@bp.get("/poses")
@access.reference_access
def poses():
    q = (request.args.get("q") or "").strip()[:100]
    series_slug = (request.args.get("series") or "").strip()[:60]
    summaries = queries.series_summaries()
    if series_slug and series_slug not in {s["series"].slug for s in summaries}:
        series_slug = ""
    rows, total = queries.library(q, series_slug or None)
    return render_template("ashtanga/poses.html", rows=rows, total=total, q=q, series_slug=series_slug,
                           all_series=[s["series"] for s in summaries], limited=total > len(rows),
                           pose_total=queries.pose_count())


@bp.get("/poses/<slug>")
@access.reference_access
def pose(slug):
    row = queries.get_pose(slug)
    if row is None:
        abort(404)
    prep = present.preparatory_links(row.detail, queries.poses_by_slug)
    return render_template("ashtanga/pose.html", pose=row, appearances=queries.appearances(row),
                           detail=row.detail, photos=_pose_photos(row), preparatory=prep)


@bp.get("/assets/<key>.svg")
@access.reference_access
def asset(key):
    """One illustration, read from the packaged assets folder. Only a registered asset key is
    served, the stored path is checked to stay inside that folder, and the response cannot run
    script even if a bad file ever got in."""
    if not ASSET_KEY_RE.fullmatch(key):
        abort(404)
    row = db.session.scalars(db.select(AshAsset).where(AshAsset.key == key)).first()
    if row is None or row.media_type != "image/svg+xml":
        abort(404)
    base = os.path.realpath(ASSETS_DIR)
    full = os.path.realpath(os.path.join(base, row.file_path))
    if os.path.commonpath([base, full]) != base or not os.path.isfile(full):
        abort(404)
    with open(full, "rb") as fh:
        body = fh.read()
    resp = Response(body, mimetype=row.media_type)
    resp.set_etag(row.sha256)
    scope = "public" if access.public_reference() else "private"
    resp.headers["Cache-Control"] = f"{scope}, max-age={ASSET_MAX_AGE}"
    resp.headers["Content-Security-Policy"] = SVG_CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp.make_conditional(request)


@bp.get("/photos/<int:photo_id>")
@access.reference_access
def photo(photo_id):
    """One downloaded pose photo. Served from the photo folder by its row, never by a path the
    request names; the stored bytes were checked to be a JPEG, PNG or WebP when fetched."""
    row = db.session.get(AshPosePhoto, photo_id)
    full = extras.photo_path(row) if row is not None and not row.hidden else None
    if full is None:
        abort(404)
    with open(full, "rb") as fh:
        body = fh.read()
    resp = Response(body, mimetype=row.media_type or "application/octet-stream")
    resp.set_etag(row.sha256)
    scope = "public" if access.public_reference() else "private"
    resp.headers["Cache-Control"] = f"{scope}, max-age={ASSET_MAX_AGE}"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp.make_conditional(request)


@bp.get("/about")
@access.reference_access
def about():
    return render_template("ashtanga/about.html")


from platform_app.apps.ashtanga import cli  # noqa: E402,F401  (registers `flask ashtanga ...`)
