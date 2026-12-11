import pytest

from semquill.domain.artifacts import (
    Artifact as A,
    ArtifactState as S,
    ArtifactStates,
    StaleArtifactError,
    downstream,
)

ALL_DERIVED = {A.TEI, A.TEI_VALIDATION, A.RDF, A.PROVENANCE, A.SHACL_VALIDATION}


def _all_current() -> ArtifactStates:
    st = ArtifactStates()
    for i in (A.SOURCE, A.ANNOTATIONS, A.PROFILE, A.MAPPING, A.SHAPES):
        st.changed(i)
    for d in (A.TEI, A.TEI_VALIDATION, A.RDF, A.PROVENANCE, A.SHACL_VALIDATION):
        st.mark_current(d)
    return st


def test_initially_missing():
    st = ArtifactStates()
    assert all(s is S.MISSING for s in st.as_dict().values())


def test_annotation_change_rule():
    assert downstream(A.ANNOTATIONS) == ALL_DERIVED
    st = _all_current()
    st.changed(A.ANNOTATIONS)
    assert {a for a, s in st.as_dict().items() if s is S.STALE} == ALL_DERIVED


def test_mapping_change_rule():
    st = _all_current()
    st.changed(A.MAPPING)
    stale = {a for a, s in st.as_dict().items() if s is S.STALE}
    assert stale == {A.RDF, A.PROVENANCE, A.SHACL_VALIDATION}
    assert st.is_current(A.TEI) and st.is_current(A.TEI_VALIDATION)


def test_shapes_change_rule():
    st = _all_current()
    st.changed(A.SHAPES)
    stale = {a for a, s in st.as_dict().items() if s is S.STALE}
    assert stale == {A.SHACL_VALIDATION}


def test_missing_stays_missing_on_upstream_change():
    st = ArtifactStates()
    st.changed(A.SOURCE)
    st.changed(A.ANNOTATIONS)
    assert st[A.TEI] is S.MISSING


def test_cannot_mark_current_with_stale_dependency():
    st = _all_current()
    st.changed(A.ANNOTATIONS)
    with pytest.raises(StaleArtifactError):
        st.mark_current(A.TEI_VALIDATION)  # TEI not regenerated yet
    st.mark_current(A.TEI)
    st.mark_current(A.TEI_VALIDATION)
    assert st.is_current(A.TEI_VALIDATION)
    assert st[A.RDF] is S.STALE


def test_regenerating_tei_restales_its_validation():
    st = _all_current()
    st.mark_current(A.TEI)
    assert st[A.TEI_VALIDATION] is S.STALE


def test_error_state_staling_downstream():
    st = _all_current()
    st.mark_error(A.TEI)
    assert st[A.TEI] is S.ERROR
    assert st[A.TEI_VALIDATION] is S.STALE
    with pytest.raises(StaleArtifactError):
        st.mark_current(A.TEI_VALIDATION)


def test_input_derived_misuse():
    st = ArtifactStates()
    with pytest.raises(ValueError):
        st.changed(A.TEI)
    with pytest.raises(ValueError):
        st.mark_error(A.SOURCE)


def test_provenance_tied_to_rdf():
    st = _all_current()
    st.mark_current(A.RDF)  # RDF regenerated: old provenance no longer describes it
    assert st[A.PROVENANCE] is S.STALE
    assert st[A.SHACL_VALIDATION] is S.STALE
    st.mark_current(A.PROVENANCE)
    assert st.is_current(A.PROVENANCE)


def test_tei_regeneration_stales_rdf_and_provenance():
    st = _all_current()
    st.changed(A.ANNOTATIONS)
    st.mark_current(A.TEI)
    assert st[A.RDF] is S.STALE and st[A.PROVENANCE] is S.STALE
    with pytest.raises(StaleArtifactError):
        st.mark_current(A.PROVENANCE)
    st.mark_current(A.RDF)
    st.mark_current(A.PROVENANCE)


def test_shacl_requires_current_provenance():
    st = _all_current()
    st.mark_error(A.PROVENANCE)
    with pytest.raises(StaleArtifactError):
        st.mark_current(A.SHACL_VALIDATION)
