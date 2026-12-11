"""Scholarly encoding: TXT -> annotation -> TEI -> Relax NG -> valid TEI."""

from pathlib import Path
import hashlib
import shutil

from lxml import etree

from semquill.domain.annotation import Target
from semquill.domain.artifacts import Artifact, ArtifactState
from semquill.importers.txt import import_txt
from semquill.profiles.loader import builtin_profile
from semquill.project.project import Project
from semquill.validation.result import TraceTarget

DATA = Path(__file__).parent / "data" / "lovelace_letter.txt"


def span(block, text):
    start = block.text.index(text)
    return Target(block.id, start, start + len(text))


def test_scholarly_encoding(tmp_path):
    original = tmp_path / "letter.txt"
    shutil.copyfile(DATA, original)
    raw = original.read_bytes()

    # 1. Import TXT (source preservation).
    source = import_txt(original)
    assert source.checksum == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert [b.order for b in source.blocks] == [0, 1, 2]
    title, letter, _ = source.blocks

    # 2. Annotate with profile-defined types.
    profile = builtin_profile()
    project = Project(source, profile)
    ada = project.annotate(span(title, "Ada Lovelace"), "person", {"ref": "https://www.wikidata.org/wiki/Q7259"})
    babbage = project.annotate(span(title, "Charles Babbage"), "person")
    london = project.annotate(span(letter, "London"), "place")
    date = project.annotate(span(letter, "1843-07-10"), "date", {"when": "1843-07-10"})
    menabrea = project.annotate(span(letter, "Luigi Menabrea"), "person")
    ids = {a.id for a in project.annotations}
    assert len(ids) == 5

    # Source position -> annotation.
    assert project.annotations_at(letter.id, london.target.start + 1) == [london]

    # 3. Generate TEI: text preserved, annotations -> profile elements, stable xml:ids.
    tei = project.generate_tei()
    for block in source.blocks:
        assert "".join(tei.node(tei.block_to_xml_id[block.id]).itertext()) == block.text
    for ann, element in [(ada, "persName"), (babbage, "persName"), (london, "placeName"),
                         (date, "date"), (menabrea, "persName")]:
        node = tei.node_for_annotation(ann.id)
        assert etree.QName(node).localname == element
        assert "".join(node.itertext()) == ann.annotated_text(source)
        assert tei.annotation_for_xml_id(node.get("{http://www.w3.org/XML/1998/namespace}id")) == ann.id
    assert tei.node_for_annotation(ada.id).get("ref") == "https://www.wikidata.org/wiki/Q7259"
    assert tei.node_for_annotation(date.id).get("when") == "1843-07-10"

    # 4. Relax NG validation -> valid TEI.
    report = project.validate_tei()
    assert report.conforms, report.results
    assert project.state(Artifact.TEI_VALIDATION) is ArtifactState.CURRENT

    # Exported TEI is standard XML, valid outside the application.
    exported = tmp_path / "letter.tei.xml"
    tei.write(exported)
    schema = etree.RelaxNG(etree.parse(str(profile.schema_path)))
    assert schema.validate(etree.parse(str(exported)))

    # Invalid TEI is detected and traced back to the annotation; repair restores validity.
    project.modify_annotation(date.id, properties={"when": "10 July 1843"})
    assert project.state(Artifact.TEI_VALIDATION) is ArtifactState.STALE
    project.generate_tei()
    report = project.validate_tei()
    assert not report.conforms
    assert TraceTarget("annotation", date.id) in {r.trace_target for r in report.results}
    project.modify_annotation(date.id, properties={"when": "1843-07-10"})
    project.generate_tei()
    assert project.validate_tei().conforms

    # Annotation identity survives regeneration; the original file is untouched.
    assert project.tei.annotation_to_xml_id == tei.annotation_to_xml_id
    assert original.read_bytes() == raw
