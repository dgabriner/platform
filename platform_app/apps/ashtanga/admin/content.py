"""Owner admin for the Ashtanga reference content: this is where a teacher's corrections go.
Move a row's review status to in_review or reviewed and `flask ashtanga load --refresh` will
leave it alone."""
from platform_app.apps.ashtanga.models import (
    AshAsset, AshPose, AshPoseDetail, AshPosePhoto, AshPosition, AshSection, AshSeries,
)
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db

CATEGORY = "Ashtanga"
STATUSES = [("draft", "Draft"), ("in_review", "In review"), ("reviewed", "Reviewed")]


class _ReviewedView(OwnerModelView):
    form_choices = {"review_status": STATUSES}
    column_filters = ("review_status",)
    column_default_sort = ("id", False)


class SeriesAdmin(_ReviewedView):
    column_list = ("id", "slug", "name", "traditional_name", "sort_order", "review_status", "updated_at")
    column_searchable_list = ("slug", "name", "traditional_name")
    form_columns = ("slug", "name", "traditional_name", "summary", "sort_order", "review_status")


class SectionAdmin(_ReviewedView):
    column_list = ("id", "series", "slug", "name", "sort_order", "review_status")
    column_searchable_list = ("slug", "name")
    column_filters = ("series.slug", "review_status")
    form_columns = ("series", "slug", "name", "sort_order", "review_status")


class AssetAdmin(_ReviewedView):
    column_list = ("id", "key", "kind", "file_path", "review_status", "updated_at")
    column_searchable_list = ("key", "file_path")
    form_columns = ("key", "kind", "file_path", "sha256", "alt_text", "review_status")


class PoseAdmin(_ReviewedView):
    column_list = ("id", "slug", "sanskrit_name", "english_name", "asset", "review_status", "updated_at")
    column_searchable_list = ("slug", "sanskrit_name", "english_name")
    form_columns = ("slug", "sanskrit_name", "english_name", "asset", "review_status")


class PositionAdmin(_ReviewedView):
    column_list = ("id", "source_key", "section", "sort_order", "pose", "english_label", "review_status")
    column_searchable_list = ("source_key", "english_label", "note")
    column_filters = ("section.slug", "review_status", "breath", "side")
    form_columns = ("section", "pose", "sort_order", "label", "english_label", "note", "vinyasa_count",
                    "breath", "hold_breaths", "side", "review_status")
    form_choices = {"review_status": STATUSES, "breath": [("inhale", "Inhale"), ("exhale", "Exhale")],
                    "side": [("left", "Left"), ("right", "Right")]}


class PoseDetailAdmin(_ReviewedView):
    column_list = ("id", "pose", "drishti", "source", "review_status", "updated_at")
    column_searchable_list = ("summary", "drishti")
    form_columns = ("pose", "summary", "drishti", "drishti_note", "vinyasa_entry", "review_status")
    # The list fields (how_to, cues, modifications, ...) are JSON lists; correct them in the seed file
    # and run `flask ashtanga load --refresh` while the row is still draft.


class PosePhotoAdmin(_ReviewedView):
    column_list = ("id", "pose", "rank", "source", "license", "match", "file_name", "fetch_error", "hidden",
                   "review_status")
    column_searchable_list = ("title", "creator", "page_url")
    column_filters = ("source", "license", "match", "hidden", "review_status")
    form_columns = ("pose", "rank", "match", "note", "hidden", "review_status")
    form_choices = {"review_status": STATUSES,
                    "match": [("exact", "Exact"), ("close", "Close"), ("base-pose", "Base pose")]}


def register(admin):
    admin.add_view(SeriesAdmin(AshSeries, db.session, name="Series", endpoint="admin_ash_series", category=CATEGORY))
    admin.add_view(SectionAdmin(AshSection, db.session, name="Sections", endpoint="admin_ash_sections",
                                category=CATEGORY))
    admin.add_view(PoseAdmin(AshPose, db.session, name="Poses", endpoint="admin_ash_poses", category=CATEGORY))
    admin.add_view(AssetAdmin(AshAsset, db.session, name="Illustrations", endpoint="admin_ash_assets",
                              category=CATEGORY))
    admin.add_view(PositionAdmin(AshPosition, db.session, name="Positions", endpoint="admin_ash_positions",
                                 category=CATEGORY))
    admin.add_view(PoseDetailAdmin(AshPoseDetail, db.session, name="Pose details", endpoint="admin_ash_pose_details",
                                   category=CATEGORY))
    admin.add_view(PosePhotoAdmin(AshPosePhoto, db.session, name="Pose photos", endpoint="admin_ash_pose_photos",
                                  category=CATEGORY))
