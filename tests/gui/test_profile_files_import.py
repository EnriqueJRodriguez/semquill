"""The main window imports a profile kept as plain files (JSON or its Relax NG schema)."""

from pathlib import Path

import pytest

D93 = Path(__file__).parents[2] / "evaluation" / "d93" / "initial-project" / "profile"


@pytest.mark.parametrize("name", ["profile.json", "tei_linked.rng"])
def test_profile_json_or_rng_is_imported_and_activated(lorca, name):
    assert lorca.import_profile_package(D93 / name), lorca.messages
    profile = lorca.project.profile
    assert profile.id == "mckg-d93-compensation"
    assert "employer" in {r.annotation_type for r in profile.rules}


def test_a_schema_without_its_profile_changes_nothing(lorca, tmp_path):
    before = lorca.project.profile
    lonely = tmp_path / "tei_linked.rng"
    lonely.write_bytes((D93 / "tei_linked.rng").read_bytes())
    assert not lorca.import_profile_package(lonely)
    assert lorca.project.profile == before
    assert any("schema alone is not a profile" in m for m in lorca.messages)
