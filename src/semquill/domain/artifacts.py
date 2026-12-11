"""Artifact states and upstream/downstream dependency propagation."""

from __future__ import annotations

from enum import StrEnum


class ArtifactState(StrEnum):
    CURRENT = "current"
    STALE = "stale"
    MISSING = "missing"
    ERROR = "error"


class Artifact(StrEnum):
    # user-authored inputs
    SOURCE = "source"
    ANNOTATIONS = "annotations"
    PROFILE = "profile"
    MAPPING = "mapping"
    SHAPES = "shapes"
    # derived artifacts
    TEI = "tei"
    TEI_VALIDATION = "tei_validation"
    RDF = "rdf"
    PROVENANCE = "provenance"
    SHACL_VALIDATION = "shacl_validation"


DEPENDENCIES: dict[Artifact, frozenset[Artifact]] = {
    Artifact.TEI: frozenset({Artifact.SOURCE, Artifact.ANNOTATIONS, Artifact.PROFILE}),
    Artifact.TEI_VALIDATION: frozenset({Artifact.TEI, Artifact.PROFILE}),
    Artifact.RDF: frozenset({Artifact.TEI, Artifact.MAPPING}),
    # Provenance describes one specific RDF graph and is produced with it.
    Artifact.PROVENANCE: frozenset({Artifact.RDF}),
    # SHACL results are traced to the source through provenance.
    Artifact.SHACL_VALIDATION: frozenset({Artifact.RDF, Artifact.PROVENANCE, Artifact.SHAPES}),
}

INPUTS = frozenset(a for a in Artifact if a not in DEPENDENCIES)


class StaleArtifactError(RuntimeError):
    """A derived artifact was requested or produced while not current."""


def downstream(artifact: Artifact) -> set[Artifact]:
    """All artifacts that transitively depend on ``artifact``."""
    result: set[Artifact] = set()
    frontier = [artifact]
    while frontier:
        current = frontier.pop()
        for derived, deps in DEPENDENCIES.items():
            if current in deps and derived not in result:
                result.add(derived)
                frontier.append(derived)
    return result


class ArtifactStates:
    """Tracks the state of every artifact of a project.

    Any change to an artifact (an input edited, or a derived artifact
    regenerated / failing) marks every existing downstream artifact STALE,
    so an old result can never be presented as current.
    """

    def __init__(self) -> None:
        self._states = {a: ArtifactState.MISSING for a in Artifact}

    def __getitem__(self, artifact: Artifact) -> ArtifactState:
        return self._states[artifact]

    def is_current(self, artifact: Artifact) -> bool:
        return self._states[artifact] is ArtifactState.CURRENT

    def as_dict(self) -> dict[Artifact, ArtifactState]:
        return dict(self._states)

    def changed(self, artifact: Artifact) -> None:
        """Record that an input was set or edited."""
        if artifact not in INPUTS:
            raise ValueError(f"{artifact} is derived; use mark_current/mark_error")
        self._states[artifact] = ArtifactState.CURRENT
        self._invalidate_downstream(artifact)

    def mark_current(self, artifact: Artifact) -> None:
        """Record that a derived artifact was (re)generated from current inputs."""
        stale = [d for d in DEPENDENCIES[artifact] if not self.is_current(d)]
        if stale:
            names = ", ".join(sorted(stale))
            raise StaleArtifactError(f"cannot mark {artifact} current; not current: {names}")
        self._states[artifact] = ArtifactState.CURRENT
        self._invalidate_downstream(artifact)

    def mark_error(self, artifact: Artifact) -> None:
        """Record that (re)generating a derived artifact failed."""
        if artifact in INPUTS:
            raise ValueError(f"{artifact} is an input")
        self._states[artifact] = ArtifactState.ERROR
        self._invalidate_downstream(artifact)

    def _invalidate_downstream(self, artifact: Artifact) -> None:
        for d in downstream(artifact):
            if self._states[d] is not ArtifactState.MISSING:
                self._states[d] = ArtifactState.STALE
