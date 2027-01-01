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
    detail = db.relationship("AshPoseDetail", back_populates="pose", uselist=False,
                             cascade="all, delete-orphan", passive_deletes=True)
    photos = db.relationship("AshPosePhoto", back_populates="pose", order_by="AshPosePhoto.rank",
                             cascade="all, delete-orphan", passive_deletes=True)

    @property
    def shown_photos(self):
        """Photos with a stored copy that nobody hid, best first."""
        return [p for p in self.photos if p.file_name and not p.hidden]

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


# Traditional Ashtanga gaze points (drishti). Keys are stored; labels are for display.
DRISHTI = {
    "nasagra": ("Nasagra", "Tip of the nose"),
    "bhrumadhya": ("Bhrumadhya", "Between the eyebrows"),
    "nabhi": ("Nabhi", "Navel"),
    "hastagra": ("Hastagra", "Hand"),
    "padayoragra": ("Padayoragra", "Toes"),
    "parsva-left": ("Parsva", "Far to the left"),
    "parsva-right": ("Parsva", "Far to the right"),
    "parsva": ("Parsva", "To the side"),
    "angustha": ("Angustha", "Thumbs"),
    "urdhva": ("Urdhva", "Upward"),
}
PHOTO_MATCHES = ("exact", "close", "base-pose")


class AshPoseDetail(_Timestamps, db.Model):
    """Teaching details for one pose: drishti, how to, cues, modifications, cautions and more.
    A separate row from the pose so it carries its own review status: the names can be reviewed
    while the guidance is still a draft. List fields are JSON lists of short strings."""

    __tablename__ = "ash_pose_details"

    id = db.Column(db.Integer, primary_key=True)
    pose_id = db.Column(db.Integer, db.ForeignKey("ash_poses.id", ondelete="CASCADE"), nullable=False, unique=True)
    summary = db.Column(db.Text, nullable=True)
    drishti = db.Column(db.String(120), nullable=True)  # comma separated keys of DRISHTI, in order
    drishti_note = db.Column(db.Text, nullable=True)
    vinyasa_entry = db.Column(db.Text, nullable=True)
    how_to = db.Column(db.JSON, nullable=False, default=list)
    cues = db.Column(db.JSON, nullable=False, default=list)
    modifications = db.Column(db.JSON, nullable=False, default=list)
    cautions = db.Column(db.JSON, nullable=False, default=list)
    preparatory = db.Column(db.JSON, nullable=False, default=list)
    benefits = db.Column(db.JSON, nullable=False, default=list)
    common_mistakes = db.Column(db.JSON, nullable=False, default=list)
    source = db.Column(db.String(60), nullable=False, default="draft")
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    pose = db.relationship("AshPose", back_populates="detail")

    @property
    def drishti_keys(self):
        return [k for k in (self.drishti or "").split(",") if k]

    def __repr__(self):
        return f"<AshPoseDetail {self.pose_id}>"


class AshPosePhoto(_Timestamps, db.Model):
    """One freely licensed photograph of a pose, from an outside source (Wikimedia Commons,
    Openverse). The seed records where it came from and its licence; `flask ashtanga fetch-photos`
    downloads a copy into the photo folder (outside git) and fills `file_name` and `sha256`. Only a
    photo with a stored copy is shown; rank 1 first, the rest are backups."""

    __tablename__ = "ash_pose_photos"
    __table_args__ = (
        db.CheckConstraint("rank > 0", name="rank"),
        db.CheckConstraint("match IN ('exact', 'close', 'base-pose')", name="match"),
    )

    id = db.Column(db.Integer, primary_key=True)
    source_key = db.Column(db.String(64), nullable=False, unique=True)  # sha256 of pose slug + download url
    pose_id = db.Column(db.Integer, db.ForeignKey("ash_poses.id", ondelete="CASCADE"), nullable=False, index=True)
    rank = db.Column(db.Integer, nullable=False)
    source = db.Column(db.String(60), nullable=False)
    title = db.Column(db.String(300), nullable=True)
    page_url = db.Column(db.String(1000), nullable=False)
    download_url = db.Column(db.String(1000), nullable=False)
    creator = db.Column(db.String(300), nullable=True)
    license = db.Column(db.String(60), nullable=False)
    license_url = db.Column(db.String(300), nullable=True)
    match = db.Column(db.String(20), nullable=False, default="exact")
    note = db.Column(db.String(300), nullable=True)
    # Filled by the fetch: the stored copy, named <sha256>.<ext> inside the photo folder.
    file_name = db.Column(db.String(80), nullable=True)
    media_type = db.Column(db.String(40), nullable=True)
    sha256 = db.Column(db.String(64), nullable=True)
    byte_size = db.Column(db.Integer, nullable=True)
    fetched_at = db.Column(db.DateTime, nullable=True)
    fetch_error = db.Column(db.String(300), nullable=True)
    hidden = db.Column(db.Boolean, nullable=False, default=False)  # an editor can hide a wrong photo
    review_status = db.Column(db.String(20), nullable=False, default="draft")

    pose = db.relationship("AshPose", back_populates="photos")

    def __str__(self):
        return f"{self.title or self.page_url} ({self.license})"

    def __repr__(self):
        return f"<AshPosePhoto {self.id} pose={self.pose_id} rank={self.rank}>"
