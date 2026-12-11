"""Save and reopen projects as transparent local directories.

Only authoritative inputs are persisted; derived artifacts (TEI, validation
reports) are always regenerated after reopening::

    <project>/
    ├── project.json        format version, source + profile references, checksums
    ├── annotations.json    stand-off annotations
    ├── source/<file>       original source bytes, never rewritten
    ├── profile/            profile.json + its Relax NG schema
    ├── mappings/mapping.json   semantic mapping (only if the project has one)
    └── shapes/shapes.ttl       SHACL shapes, original bytes (only if present)

All paths in project.json are relative to the project directory, so the
directory can be moved.

Format versions: **1** and **2**. Version 2 adds what a version-1
reader would refuse or silently ignore: the entity register (``"entities"`` in
annotations.json: entities without mention), visible names of entities
(``"labels"``: entity key -> name, never exported) and annotations whose
spans cross. Version **3** adds the regularised form of an annotation
(``"regularised"`` in an annotation entry; annotation contract 4). A project is written
in the lowest version able to represent it, so projects without any of these are still
written — byte for byte — in version 1 (or 2).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

from semquill import __version__
from semquill.domain.annotation import Annotation, AnnotationError, EntityRecord, Target
from semquill.domain.mapping import MappingError, SemanticMapping
from semquill.domain.profile import ProfileError, TEIProfile
from semquill.domain.source import SourceDocument
from semquill.importers import txt
from semquill.importers.txt import SourceImportError
from semquill.mapping.serialization import load_mapping, mapping_to_dict
from semquill.profiles.loader import load_profile, profile_to_dict
from semquill.project.project import Project
from semquill.validation.shapes import ShapesError, ShapesGraph

FORMAT_VERSION = 1  # written when the project needs nothing newer
FORMAT_VERSIONS = (1, 2, 3)  # readable
PROJECT_FILE = "project.json"
ANNOTATIONS_FILE = "annotations.json"
SOURCE_DIR = "source"
PROFILE_DIR = "profile"
PROFILE_FILE = "profile.json"
MAPPING_PATH = "mappings/mapping.json"
SHAPES_PATH = "shapes/shapes.ttl"

# importer id -> (version, import function). Re-importing the preserved bytes
# with the same importer version reproduces identical blocks and block ids.
IMPORTERS = {txt.IMPORTER_ID: (txt.IMPORTER_VERSION, txt.import_txt)}

_ANNOTATION_KEYS = {"id", "target", "text", "type", "properties", "profile_rule_id"}
_TARGET_KEYS = {"block_id", "start", "end"}
_RECORD_KEYS = {"id", "type", "label", "properties", "profile_rule_id"}


def format_version(project: Project) -> int:
    """The lowest project format version able to represent ``project``."""
    if any(a.regularised is not None for a in project.annotations):
        return 3
    return 2 if project.records or project.crossing() or project.labels else FORMAT_VERSION


class PersistenceError(Exception):
    """A project cannot be saved or reopened."""


class UnsupportedFormatVersionError(PersistenceError):
    """project.json declares a format version this application cannot read."""


class MissingProfileError(PersistenceError):
    """The project's profile files are missing; ``profile_id``/``version`` name it."""

    def __init__(self, message: str, profile_id: str, version: str) -> None:
        super().__init__(message)
        self.profile_id, self.version = profile_id, version


class SourceIntegrityError(PersistenceError):
    """Source bytes do not match the recorded SHA-256 checksum."""


# --- save -------------------------------------------------------------------


def save_project(project: Project, directory: str | Path) -> Path:
    """Write the project's authoritative state to ``directory``.

    ``directory`` must be new, empty, or an existing project of the same source.
    """
    directory = Path(directory)
    source, profile = project.source, project.profile
    _check_save_target(directory, source)

    source_name = PurePath(source.original_file).name
    source_rel = f"{SOURCE_DIR}/{source_name}"
    raw = _source_bytes(source, [Path(source.original_file), directory / source_rel])

    schema_name = profile.schema_path.name
    if schema_name == PROFILE_FILE:
        raise PersistenceError(f"profile schema may not be named {PROFILE_FILE!r}")
    try:
        schema_bytes = profile.schema_path.read_bytes()
    except OSError as exc:
        raise PersistenceError(f"profile schema not readable: {exc}") from exc

    _write(directory / source_rel, raw)
    _write(directory / PROFILE_DIR / schema_name, schema_bytes)
    _write_json(directory / PROFILE_DIR / PROFILE_FILE, profile_to_dict(profile, schema_name))
    stored: dict[str, Any] = {
        "annotations": [_annotation_to_dict(a, source) for a in project.annotations]}
    if project.records:
        stored["entities"] = [_record_to_dict(r) for r in project.records]
    if project.labels:
        stored["labels"] = dict(sorted(project.labels.items()))
    _write_json(directory / ANNOTATIONS_FILE, stored)
    mapping_file = _inside(directory, MAPPING_PATH)
    if project.mapping is not None:
        _write_json(mapping_file, mapping_to_dict(project.mapping))
    elif mapping_file.is_file():
        mapping_file.unlink()  # mapping removed since the last save
    shapes_file = _inside(directory, SHAPES_PATH)
    if project.shapes is not None:
        _write(shapes_file, project.shapes.data)  # original bytes, verbatim
    elif shapes_file.is_file():
        shapes_file.unlink()
    # project.json is written last: a directory without it is not a project.
    meta = {
        "project_format_version": format_version(project),
        "application_version": __version__,
        "source": {
            "path": source_rel,
            "media_type": source.media_type,
            "importer_id": source.importer_id,
            "importer_version": source.importer_version,
            "sha256": _sha256(raw),
        },
        "profile": {
            "path": f"{PROFILE_DIR}/{PROFILE_FILE}",
            "id": profile.id,
            "version": profile.version,
            "schema_sha256": _sha256(schema_bytes),
        },
        "annotations": ANNOTATIONS_FILE,
    }
    if project.mapping is not None:
        meta["mapping"] = {
            "path": MAPPING_PATH,
            "id": project.mapping.id,
            "version": project.mapping.version,
        }
    if project.shapes is not None:
        meta["shapes"] = {
            "path": SHAPES_PATH,
            "sha256": project.shapes.checksum.removeprefix("sha256:"),
            "origin": project.shapes.origin,
        }
    _write_json(directory / PROJECT_FILE, meta)
    return directory


def _check_save_target(directory: Path, source: SourceDocument) -> None:
    if not directory.exists():
        return
    if not directory.is_dir():
        raise PersistenceError(f"{directory} is not a directory")
    if not any(directory.iterdir()):
        return
    try:
        meta = _read_json(directory / PROJECT_FILE)
        existing = meta["source"]["sha256"]
    except (PersistenceError, KeyError, TypeError):
        raise PersistenceError(
            f"{directory} is not empty and is not a project; refusing to overwrite"
        ) from None
    if f"sha256:{existing}" != source.checksum:
        raise PersistenceError(f"{directory} holds a project of a different source")


def _source_bytes(source: SourceDocument, candidates: list[Path]) -> bytes:
    """Original bytes from the first candidate whose checksum matches."""
    for path in candidates:
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if f"sha256:{_sha256(raw)}" == source.checksum:
            return raw
    raise SourceIntegrityError(
        f"no copy of the source matching {source.checksum} is available "
        f"(looked at: {', '.join(str(c) for c in candidates)})"
    )


def _annotation_to_dict(a: Annotation, source: SourceDocument) -> dict[str, Any]:
    return {
        "id": a.id,
        "target": {"block_id": a.target.block_id, "start": a.target.start, "end": a.target.end},
        "text": a.annotated_text(source),
        "type": a.type,
        "properties": dict(a.properties),
        "profile_rule_id": a.profile_rule_id,
    } | ({"regularised": a.regularised} if a.regularised is not None else {})


def _record_to_dict(r: EntityRecord) -> dict[str, Any]:
    return {"id": r.id, "type": r.type, "label": r.label, "properties": dict(r.properties),
            "profile_rule_id": r.profile_rule_id}


# --- open -------------------------------------------------------------------


def open_project(directory: str | Path, profile: TEIProfile | None = None) -> Project:
    """Reopen a saved project. Derived artifacts start MISSING.

    The project's own copy of its profile is used. Only if that copy is missing
    (:class:`MissingProfileError`) may ``profile`` supply it, and only when it is
    the very profile recorded: same id, version and schema checksum. Nothing is
    ever replaced by a different profile."""
    directory = Path(directory)
    meta = _read_json(directory / PROJECT_FILE)
    if not isinstance(meta, dict):
        raise PersistenceError(f"{PROJECT_FILE}: expected an object")
    version = meta.get("project_format_version")
    if not _is_int(version):
        raise PersistenceError(f"{PROJECT_FILE}: missing or invalid project_format_version")
    if version not in FORMAT_VERSIONS:
        raise UnsupportedFormatVersionError(
            f"project format version {version} is not supported (supported: "
            f"{', '.join(map(str, FORMAT_VERSIONS))})"
        )

    try:
        source = _open_source(directory, meta["source"])
        profile = _open_profile(directory, meta["profile"], profile)
        entries, records, labels = _open_annotations(directory, meta["annotations"], version)
        mapping = _open_mapping(directory, meta["mapping"]) if "mapping" in meta else None
        shapes = _open_shapes(directory, meta["shapes"]) if "shapes" in meta else None
    except (KeyError, TypeError) as exc:
        raise PersistenceError(f"{PROJECT_FILE}: malformed ({exc!r})") from exc

    try:
        project = Project(
            source,
            profile,
            (annotation for annotation, _ in entries),
            mapping=mapping,
            shapes=shapes,
            records=records,
            labels=labels,
        )
    except AnnotationError as exc:
        raise PersistenceError(f"{ANNOTATIONS_FILE}: {exc}") from exc
    for annotation, text in entries:
        actual = project.annotation(annotation.id).annotated_text(source)
        if actual != text:
            raise PersistenceError(
                f"{ANNOTATIONS_FILE}: annotation {annotation.id!r} now covers {actual!r}, "
                f"saved as {text!r}"
            )
    return project


def _open_source(directory: Path, meta: dict) -> SourceDocument:
    path = _inside(directory, _str(meta["path"], "source.path"))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise PersistenceError(f"missing required source file: {exc}") from exc
    expected = _str(meta["sha256"], "source.sha256")
    if _sha256(raw) != expected:
        raise SourceIntegrityError(
            f"{path.name}: checksum mismatch (expected sha256 {expected}, got {_sha256(raw)})"
        )

    importer_id = _str(meta["importer_id"], "source.importer_id")
    if importer_id not in IMPORTERS:
        raise PersistenceError(f"unknown importer {importer_id!r}")
    version, importer = IMPORTERS[importer_id]
    if meta["importer_version"] != version:
        raise PersistenceError(
            f"source was imported with {importer_id} v{meta['importer_version']}, "
            f"this application has v{version}"
        )
    try:
        source = importer(path)
    except SourceImportError as exc:
        raise PersistenceError(str(exc)) from exc
    if source.media_type != meta["media_type"]:
        raise PersistenceError(f"source media type {meta['media_type']!r} does not match")
    return source


def _open_profile(directory: Path, meta: dict, supplied: TEIProfile | None = None) -> TEIProfile:
    path = _inside(directory, _str(meta["path"], "profile.path"))
    if not path.is_file() or (supplied is None and not _schema_present(path)):
        if supplied is None:
            raise MissingProfileError(
                f"the project's profile “{meta['id']}” version {meta['version']} is missing "
                f"from the project ({path.parent.name}/); locate a package of that profile",
                str(meta["id"]), str(meta["version"]))
        profile = supplied
    else:
        try:
            profile = load_profile(path)
        except ProfileError as exc:
            raise PersistenceError(f"invalid profile: {exc}") from exc
    if (profile.id, profile.version) != (meta["id"], meta["version"]):
        raise PersistenceError(
            f"profile reference {meta['id']!r} v{meta['version']} does not match "
            f"stored profile {profile.id!r} v{profile.version}"
        )
    if _sha256(profile.schema_path.read_bytes()) != meta["schema_sha256"]:
        raise PersistenceError(f"profile schema {profile.schema_path.name} checksum mismatch")
    return profile


def _schema_present(profile_file: Path) -> bool:
    try:
        schema = json.loads(profile_file.read_text(encoding="utf-8"))["schema"]
        return (profile_file.parent / schema).is_file()
    except (OSError, KeyError, TypeError, ValueError):
        return True  # malformed: let load_profile report it


def _open_mapping(directory: Path, meta: dict) -> SemanticMapping:
    path = _inside(directory, _str(meta["path"], "mapping.path"))
    if not path.is_file():
        raise PersistenceError(f"missing required mapping file: {path}")
    try:
        mapping = load_mapping(path)
    except MappingError as exc:
        raise PersistenceError(f"invalid mapping: {exc}") from exc
    if (mapping.id, mapping.version) != (meta["id"], meta["version"]):
        raise PersistenceError(
            f"mapping reference {meta['id']!r} v{meta['version']} does not match "
            f"stored mapping {mapping.id!r} v{mapping.version}"
        )
    return mapping


def _open_shapes(directory: Path, meta: dict) -> ShapesGraph:
    path = _inside(directory, _str(meta["path"], "shapes.path"))
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PersistenceError(f"missing required shapes file: {exc}") from exc
    expected = _str(meta["sha256"], "shapes.sha256")
    if _sha256(data) != expected:
        raise PersistenceError(
            f"{path.name}: shapes checksum mismatch (expected {expected}, got {_sha256(data)})"
        )
    try:
        return ShapesGraph.from_bytes(data, _str(meta["origin"], "shapes.origin"))
    except ShapesError as exc:
        raise PersistenceError(f"invalid shapes: {exc}") from exc


def _open_annotations(directory: Path, rel: str, version: int = FORMAT_VERSION
                      ) -> tuple[list[tuple[Annotation, str]], list[EntityRecord], dict]:
    path = _inside(directory, _str(rel, "annotations"))
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("annotations"), list):
        raise PersistenceError(f"{ANNOTATIONS_FILE}: expected an object with an 'annotations' list")
    allowed = {"annotations"} | ({"entities", "labels"} if version >= 2 else set())
    if set(data) - allowed:
        raise PersistenceError(f"{ANNOTATIONS_FILE}: unexpected key(s) {sorted(set(data) - allowed)} "
                               f"for project format version {version}")
    entries = [_annotation_from_dict(entry, i, version)
               for i, entry in enumerate(data["annotations"])]
    raw = data.get("entities", [])
    if not isinstance(raw, list):
        raise PersistenceError(f"{ANNOTATIONS_FILE}: 'entities' must be a list")
    labels = data.get("labels", {})
    if not isinstance(labels, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in labels.items()):
        raise PersistenceError(f"{ANNOTATIONS_FILE}: 'labels' must map entity keys to names")
    return entries, [_record_from_dict(entry, i) for i, entry in enumerate(raw)], labels


def _record_from_dict(d: Any, index: int) -> EntityRecord:
    where = f"{ANNOTATIONS_FILE}.entities[{index}]"
    if not isinstance(d, dict) or set(d) != _RECORD_KEYS:
        raise PersistenceError(f"{where}: expected keys {sorted(_RECORD_KEYS)}")
    props = d["properties"]
    if not isinstance(props, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in props.items()
    ):
        raise PersistenceError(f"{where}.properties: expected string-to-string object")
    rule_id = d["profile_rule_id"]
    if rule_id is not None and not isinstance(rule_id, str):
        raise PersistenceError(f"{where}.profile_rule_id: expected string or null")
    return EntityRecord(_str(d["id"], f"{where}.id"), _str(d["type"], f"{where}.type"),
                        _str(d["label"], f"{where}.label"), props, rule_id)


def _annotation_from_dict(d: Any, index: int, version: int = FORMAT_VERSION
                          ) -> tuple[Annotation, str]:
    where = f"{ANNOTATIONS_FILE}[{index}]"
    optional = {"regularised"} if version >= 3 else set()
    if not isinstance(d, dict) or not (_ANNOTATION_KEYS <= set(d) <= _ANNOTATION_KEYS | optional):
        raise PersistenceError(f"{where}: expected keys {sorted(_ANNOTATION_KEYS)}"
                               + (f" (optional: {sorted(optional)})" if optional else ""))
    t = d["target"]
    if not isinstance(t, dict) or set(t) != _TARGET_KEYS:
        raise PersistenceError(f"{where}.target: expected keys {sorted(_TARGET_KEYS)}")
    if not (_is_int(t["start"]) and _is_int(t["end"])):
        raise PersistenceError(f"{where}.target: start/end must be integers")
    props = d["properties"]
    if not isinstance(props, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in props.items()
    ):
        raise PersistenceError(f"{where}.properties: expected string-to-string object")
    rule_id = d["profile_rule_id"]
    if rule_id is not None and not isinstance(rule_id, str):
        raise PersistenceError(f"{where}.profile_rule_id: expected string or null")
    annotation = Annotation(
        id=_str(d["id"], f"{where}.id"),
        target=Target(_str(t["block_id"], f"{where}.target.block_id"), t["start"], t["end"]),
        type=_str(d["type"], f"{where}.type"),
        properties=props,
        profile_rule_id=rule_id,
        regularised=_str(d["regularised"], f"{where}.regularised") if "regularised" in d else None,
    )
    return annotation, _str(d["text"], f"{where}.text")


# --- helpers ----------------------------------------------------------------


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise PersistenceError(f"{where}: expected a string")
    return value


def _inside(directory: Path, rel: str) -> Path:
    """Resolve a project-relative POSIX path, refusing anything outside the project."""
    p = PurePosixPath(rel)
    if p.is_absolute() or PurePath(rel).is_absolute() or ".." in p.parts or not p.parts:
        raise PersistenceError(f"path {rel!r} must be relative to the project directory")
    return directory.joinpath(*p.parts)


def _read_json(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PersistenceError(f"missing required file: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise PersistenceError(f"cannot read {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise PersistenceError(f"{path.name}: malformed JSON ({exc})") from exc


def _write(path: Path, data: bytes) -> None:
    """Write atomically; leave identical existing files untouched."""
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _write_json(path: Path, obj: Any) -> None:
    _write(path, (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
