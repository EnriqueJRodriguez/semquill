"""The installable linked MCKG profile package stays the profile of the initial D93 project."""

from pathlib import Path

from semquill.profiles.capabilities import LINKED_CATALOGUE
from semquill.profiles.loader import load_profile
from semquill.profiles.package import export_package, read_package

ROOT = Path(__file__).parents[2]
MCKG = ROOT / "evaluation" / "reference-materials"
ZIP = ROOT / "tests" / "fixtures" / "mckg" / "linked-d93-profile.zip"
PROFILE = ROOT / "evaluation" / "d93" / "initial-project" / "profile" / "profile.json"


def test_package_is_the_d93_profile_and_reproducible(tmp_path):
    imported, source = read_package(ZIP), load_profile(PROFILE)
    assert (imported.id, imported.version, imported.rules) == \
        (source.id, source.version, source.rules)
    assert imported.schema_path == LINKED_CATALOGUE.schema_path  # tei_linked.rng, bundled
    fresh = export_package(source, tmp_path / "again.zip")
    assert fresh.read_bytes() == ZIP.read_bytes()
