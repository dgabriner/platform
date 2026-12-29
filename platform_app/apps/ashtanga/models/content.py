"""Ashtanga reference content: series, sections, poses, illustrations and ordered positions.

These five tables are shared reference content, like the core `series` table: they carry no
`workspace_id`, anyone who may open the module sees the same rows, and only the platform owner
edits them (admin, or the idempotent loader in `platform_app.apps.ashtanga.content`). Anything a
person writes themselves (practice journal, custom sequences, progress) belongs in a later
`ash_` table that IS WorkspaceScoped and also keyed to the user. See docs/specs/ash1-ashtanga-module.md.

Shape:

    AshSeries 1--* AshSection 1--* AshPosition *--1 AshPose *--1 AshAsset

A pose is a reusable named asana or variation. A position is one numbered step of one section
of one series that points at a pose, so Utthita Trikonasana is one pose row used by every series
that includes it. Position fields that the source workbook did not encode are NULL, never zero.
"""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow

REVIEW_STATUSES = ("draft", "in_review", "reviewed")
BREATHS = ("inhale", "exhale")
SIDES = ("left", "right")


class _Timestamps:
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)


class AshSeries(_Timestamps, db.Model):
    __tablename__ = "ash_series"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(60), nullable=False, unique=True)  # url key, also the seed id
    name = db.Column(db.String(120), nullable=False)
    traditional_name = db.Column(db.String(120), nullable=True)
    summary = db.Column(db.Text, nullable=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    sections = db.relationship("AshSection", back_populates="series", order_by="AshSection.sort_order",
                               cascade="all, delete-orphan", passive_deletes=True)

    def __str__(self):
        return self.name

    def __repr__(self):
        return f"<AshSeries {self.slug}>"


class AshSection(_Timestamps, db.Model):
    __tablename__ = "ash_sections"
    __table_args__ = (
        db.UniqueConstraint("series_id", "slug", name="uq_ash_sections_series_slug"),
        db.UniqueConstraint("series_id", "sort_order", name="uq_ash_sections_series_order"),
    )

    id = db.Column(db.Integer, primary_key=True)
    series_id = db.Column(db.Integer, db.ForeignKey("ash_series.id", ondelete="CASCADE"), nullable=False)
    slug = db.Column(db.String(60), nullable=False)  # unique inside its series, e.g. "sun-a"
    name = db.Column(db.String(120), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False)
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    series = db.relationship("AshSeries", back_populates="sections")
    positions = db.relationship("AshPosition", back_populates="section", order_by="AshPosition.sort_order",
                                cascade="all, delete-orphan", passive_deletes=True)

    def __str__(self):
        return f"{self.series.name}: {self.name}" if self.series else self.name

    def __repr__(self):
        return f"<AshSection {self.id} {self.slug}>"


class AshAsset(_Timestamps, db.Model):
    """One illustration. `file_path` is relative to the app's assets folder; the bytes are served by
    the access-checked asset route, never from a public static path. `sha256` is of the file with
    line endings normalised to LF, so a Windows checkout verifies too."""

    __tablename__ = "ash_assets"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), nullable=False, unique=True)
    kind = db.Column(db.String(40), nullable=False, default="original-schematic")
    media_type = db.Column(db.String(40), nullable=False, default="image/svg+xml")
    file_path = db.Column(db.String(200), nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    alt_text = db.Column(db.String(300), nullable=True)
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    def __str__(self):
        return self.key

    def __repr__(self):
        return f"<AshAsset {self.key}>"


class AshPose(_Timestamps, db.Model):
    __tablename__ = "ash_poses"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(100), nullable=False, unique=True)
    sanskrit_name = db.Column(db.String(160), nullable=False)
    english_name = db.Column(db.String(160), nullable=False)
    # Search keys, filled by content.search_keys(): diacritics folded to lower case ASCII, and a
    # looser form that also drops "h" and doubled letters (paschimottanasana ~ pascimottanasana).
    search_text = db.Column(db.String(400), nullable=False, default="")
    search_loose = db.Column(db.String(400), nullable=False, default="")
    asset_id = db.Column(db.Integer, db.ForeignKey("ash_assets.id"), nullable=True, index=True)
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    asset = db.relationship("AshAsset")
    positions = db.relationship("AshPosition", back_populates="pose")

    @property
    def display_name(self):
        return self.sanskrit_name

    def __str__(self):
        return f"{self.sanskrit_name} ({self.english_name})"

    def __repr__(self):
        return f"<AshPose {self.slug}>"


class AshPosition(_Timestamps, db.Model):
    """One numbered step of a section. The labels and note are the source workbook's own words
    for this step; the pose carries the reusable names and illustration."""

    __tablename__ = "ash_positions"
    __table_args__ = (
        db.UniqueConstraint("section_id", "sort_order", name="uq_ash_positions_section_order"),
        db.CheckConstraint("breath IS NULL OR breath IN ('inhale', 'exhale')", name="breath"),
        db.CheckConstraint("side IS NULL OR side IN ('left', 'right')", name="side"),
        db.CheckConstraint("vinyasa_count IS NULL OR vinyasa_count > 0", name="vinyasa_count"),
        db.CheckConstraint("hold_breaths IS NULL OR hold_breaths > 0", name="hold_breaths"),
    )

    id = db.Column(db.Integer, primary_key=True)
    source_key = db.Column(db.String(120), nullable=False, unique=True)  # stable id, e.g. primary:sun-a:01
    section_id = db.Column(db.Integer, db.ForeignKey("ash_sections.id", ondelete="CASCADE"), nullable=False)
    pose_id = db.Column(db.Integer, db.ForeignKey("ash_poses.id"), nullable=False, index=True)
    sort_order = db.Column(db.Integer, nullable=False)
    label = db.Column(db.String(120), nullable=True)  # the workbook's step label, e.g. "02 - EX"
    english_label = db.Column(db.String(200), nullable=False)
    note = db.Column(db.Text, nullable=False, default="")
    vinyasa_count = db.Column(db.Integer, nullable=True)
    breath = db.Column(db.String(10), nullable=True)
    hold_breaths = db.Column(db.Integer, nullable=True)
    side = db.Column(db.String(10), nullable=True)
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    section = db.relationship("AshSection", back_populates="positions")
    pose = db.relationship("AshPose", back_populates="positions")

    def __repr__(self):
        return f"<AshPosition {self.source_key}>"
