"""Inbox buckets and area grouping. No HTTP."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from platform_app.apps.projects.inbox import buckets, group_by_area, task_bucket

TODAY = date(2026, 10, 9)


def _task(**kw):
    base = dict(status="todo", due_date=None, updated_at=None, created_at=datetime(2026, 10, 9, 12, 0))
    base.update(kw)
    return SimpleNamespace(**base)


def test_overdue_beats_stale_and_done_is_hidden():
    late = _task(due_date=TODAY - timedelta(days=1), created_at=datetime(2026, 1, 1))
    assert task_bucket(late, today=TODAY) == "overdue"
    done = _task(status="done", due_date=TODAY - timedelta(days=3))
    assert task_bucket(done, today=TODAY) is None


def test_due_soon_is_today_through_seven_days():
    assert task_bucket(_task(due_date=TODAY), today=TODAY) == "due_soon"
    assert task_bucket(_task(due_date=TODAY + timedelta(days=7)), today=TODAY) == "due_soon"
    later = _task(due_date=TODAY + timedelta(days=8))
    assert task_bucket(later, today=TODAY) is None


def test_stale_is_untouched_for_14_days_and_not_due_soon():
    touched = datetime(2026, 9, 25, 8, 0)  # 14 days before TODAY
    stale = _task(created_at=touched)
    assert task_bucket(stale, today=TODAY) == "stale"
    fresh = _task(created_at=datetime(2026, 9, 26, 8, 0))
    assert task_bucket(fresh, today=TODAY) is None
    # an old task that is due this week stays in due soon
    soon = _task(due_date=TODAY + timedelta(days=1), created_at=touched)
    assert task_bucket(soon, today=TODAY) == "due_soon"


def test_buckets_split_three_lists():
    rows = buckets([
        _task(due_date=TODAY - timedelta(days=2)),
        _task(due_date=TODAY + timedelta(days=1)),
        _task(created_at=datetime(2026, 9, 1)),
        _task(status="done", due_date=TODAY - timedelta(days=1)),
    ], today=TODAY)
    assert len(rows["overdue"]) == 1
    assert len(rows["due_soon"]) == 1
    assert len(rows["stale"]) == 1


def test_group_by_area_puts_suggested_names_first():
    projects = [
        SimpleNamespace(area="Technology", name="Site"),
        SimpleNamespace(area=None, name="Loose"),
        SimpleNamespace(area="SF/LV", name="Bakery"),
        SimpleNamespace(area="Side work", name="Other"),
    ]
    grouped = group_by_area(projects)
    assert [name for name, _ in grouped] == ["SF/LV", "Technology", "Side work", "No area"]
