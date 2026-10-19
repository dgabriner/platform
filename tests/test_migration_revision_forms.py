"""Guard: every migration declares its ids in the exact anchored forms update.sh greps for.

deploy/dreamhost/update.sh --rollback checks `^revision = '<id>'` and `^down_revision = ...` lines
with grep. A typed form (`revision: str = ...`) would make a valid rollback look unknown.
"""
import re
from pathlib import Path

from platform_app import BASE_DIR

VERSIONS = Path(BASE_DIR) / "migrations" / "versions"
REVISION = re.compile(r"^revision = (['\"])([A-Za-z0-9_]+)\1$", re.M)
DOWN = re.compile(r"^down_revision = (None|(['\"])[A-Za-z0-9_]+\2|\((\s*(['\"])[A-Za-z0-9_]+\4\s*,?)+\))$", re.M)


def test_every_migration_uses_the_anchored_forms():
    files = sorted(VERSIONS.glob("*.py"))
    assert files, "no migrations found"
    for path in files:
        text = path.read_text()
        assert len(REVISION.findall(text)) == 1, f"{path.name}: needs exactly one `revision = '<id>'` line"
        assert len(DOWN.findall(text)) == 1, f"{path.name}: needs exactly one `down_revision = ...` line"
        assert not re.search(r"^\s*revision\s*:", text, re.M), f"{path.name}: typed revision form"


def test_revision_ids_are_unique():
    ids = [REVISION.search(p.read_text()).group(2) for p in VERSIONS.glob("*.py")]
    assert len(ids) == len(set(ids))
