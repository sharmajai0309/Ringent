"""ringent-documents/ must be current and complete: every document mapped, the hub rebuilt after each change."""

import importlib.util
import tempfile
from pathlib import Path

_path = Path(__file__).parents[2] / "scripts" / "docs_hub" / "build.py"
_spec = importlib.util.spec_from_file_location("docs_hub_build", _path)
hub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub)


def test_every_document_in_the_repository_is_mapped_into_the_hub():
    with tempfile.TemporaryDirectory() as tmp:
        _, unmapped = hub.build(Path(tmp) / hub.HUB_NAME)
    assert unmapped == [], (
        "Add these to FILE_MAP, TREE_MAP or EXCLUDED in scripts/docs_hub/build.py: "
        f"{unmapped}"
    )


def test_hub_is_current_when_present():
    # The hub is rebuilt by scripts/docs_hub/build.py; a stale copy means a change skipped the docs.
    existing = hub.ROOT / hub.HUB_NAME
    if not existing.exists():
        return
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / hub.HUB_NAME
        hub.build(fresh)
        assert hub.same_tree(fresh, existing), (
            "ringent-documents is stale: run python3 scripts/docs_hub/build.py"
        )
