"""Raw archive retention: max age and size cap, by hand (flask data prune-archive), as a job
and from the nightly digest. Works on a tmp_path archive only; never touches instance/."""
import os
import time

import pytest

from platform_app.core.connectors.archive import archive_response, prune_archive
from platform_app.core.connectors.http import Response

NOW = 2_000_000_000.0
DAY = 86400


def _file(root, rel, size, age_days, now=NOW):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"x" * size)
    t = now - age_days * DAY
    os.utime(path, (t, t))
    return path


@pytest.fixture()
def archive(app, tmp_path):
    root = tmp_path / "raw"
    app.config.update(CONNECTOR_RAW_ARCHIVE_DIR=str(root), CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS=30,
                      CONNECTOR_RAW_ARCHIVE_MAX_MB=0)
    return root


def test_max_age_deletes_old_files_and_empty_folders(app, archive):
    old = _file(archive, "fred/2026-01-01/a.json.gz", 100, age_days=40)
    new = _file(archive, "fred/2026-02-05/b.json.gz", 100, age_days=2)
    other = _file(archive, "fred/2026-01-01/notes.txt", 5, age_days=400)   # not ours: never touched
    r = prune_archive(now=NOW)
    assert (r["deleted_files"], r["deleted_bytes"], r["kept_files"], r["kept_bytes"]) == (1, 100, 1, 100)
    assert not os.path.exists(old) and os.path.exists(new) and os.path.exists(other)


def test_size_cap_deletes_oldest_first(app, archive):
    mb = 1024 * 1024
    paths = [_file(archive, f"tiingo/2026-02-0{i}/f{i}.json.gz", mb // 2, age_days=10 - i) for i in range(1, 6)]
    r = prune_archive(max_age_days=0, max_mb=1.2, now=NOW)       # 2.5 MB on disk, cap 1.2 MB
    assert r["deleted_files"] == 3 and r["kept_bytes"] <= 1.2 * mb
    assert [os.path.exists(p) for p in paths] == [False, False, False, True, True]
    assert not os.path.exists(os.path.join(archive, "tiingo", "2026-02-01"))   # emptied folder removed


def test_age_and_cap_together_and_dry_run(app, archive):
    _file(archive, "eia/d/old.json.gz", 10, age_days=31)
    keep = [_file(archive, f"eia/d/n{i}.json.gz", 400_000, age_days=5 - i) for i in range(3)]
    dry = prune_archive(max_mb=1, now=NOW, dry_run=True)
    assert dry["deleted_files"] == 2 and dry["dry_run"] and all(os.path.exists(p) for p in keep)
    r = prune_archive(max_mb=1, now=NOW)                          # 31-day file by age, then oldest new one by size
    assert r["deleted_files"] == 2 and [os.path.exists(p) for p in keep] == [False, True, True]


def test_stale_tmp_files_are_removed_but_fresh_ones_kept(app, archive):
    stale = _file(archive, "fred/d/x.json.gz.tmp", 10, age_days=1)
    fresh = _file(archive, "fred/d/y.json.gz.tmp", 10, age_days=0)
    prune_archive(now=NOW)
    assert not os.path.exists(stale) and os.path.exists(fresh)


def test_zero_turns_limits_off_and_missing_root_is_fine(app, archive, tmp_path):
    p = _file(archive, "fred/d/a.json.gz", 10, age_days=3650)
    assert prune_archive(max_age_days=0, max_mb=0, now=NOW)["deleted_files"] == 0 and os.path.exists(p)
    assert prune_archive(root=str(tmp_path / "nope"))["deleted_files"] == 0


def test_real_archived_files_are_pruned(app, archive):
    """Files written by archive_response (gzip JSON) are what prune_archive sees."""
    from platform_app.core.connectors import get_connector
    app.config["CONNECTOR_RAW_ARCHIVE"] = True
    path = archive_response(get_connector("fred"), "https://x.invalid/a", Response(200, b'{"a": 1}'))
    assert path and path.startswith(str(archive))
    t = time.time() - 31 * DAY
    os.utime(path, (t, t))
    assert prune_archive()["deleted_files"] == 1 and not os.path.exists(path)


def test_cli_job_and_nightly_digest(app, archive):
    from platform_app.core.jobs import enqueue, run_pending
    from platform_app.core.models import Job
    now = time.time()
    _file(archive, "fred/d/a.json.gz", 10, age_days=40, now=now)
    out = app.test_cli_runner().invoke(args=["data", "prune-archive", "--dry-run"])
    assert out.exit_code == 0 and "would delete 1 file(s), 10 bytes" in out.output
    out = app.test_cli_runner().invoke(args=["data", "prune-archive", "--max-age-days", "0", "--max-mb", "0"])
    assert "deleted 0 file(s)" in out.output and "no age limit, no size cap" in out.output

    j = enqueue("prune_raw_archive")
    assert run_pending() == 1
    from platform_app.core.extensions import db
    db.session.refresh(j)
    assert j.status == "done" and j.result["deleted_files"] == 1

    _file(archive, "fred/d/b.json.gz", 7, age_days=40, now=now)
    nightly = enqueue("nightly_digest")
    run_pending()
    db.session.refresh(nightly)
    assert "raw_archive_pruned_files" not in nightly.result   # off in TestingConfig
    app.config["CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY"] = True
    nightly2 = enqueue("nightly_digest", dedupe_key="again")
    run_pending()
    db.session.refresh(nightly2)
    assert nightly2.result["raw_archive_pruned_files"] == 1 and nightly2.result["raw_archive_pruned_bytes"] == 7
    assert db.session.execute(db.select(db.func.count()).select_from(Job).where(Job.status == "failed")).scalar() == 0


def test_negative_limits_are_refused():
    from platform_app.core.config import BaseConfig

    class Bad(BaseConfig):
        CONNECTOR_RAW_ARCHIVE_MAX_MB = -1
    with pytest.raises(RuntimeError, match="0 \\(off\\) or more"):
        Bad.validate()
