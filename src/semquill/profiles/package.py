"""Portable TEI profile packages (ZIP): export and safe import.

A package contains exactly::

    profile.json   the profile (explicit constructions, schema = "schema.rng")
    schema.rng     the Relax NG schema it validates against
    README.md      human-readable summary (optional on import)

Import never touches the network, never extracts files to disk, accepts no
other entries, rejects unsafe names, and only accepts a schema whose SHA-256
matches a schema with a verified capability catalogue. A package is returned
as a profile only if every capability check passes; nothing is activated
here (activation is ``Project.set_profile``, which checks annotations).

Profiles kept as plain files are imported with the same checks: a ``*.json``
profile whose ``schema`` names a Relax NG file in the same directory, or that
``*.rng`` file itself when exactly one profile JSON in its directory
references it. Nothing is copied: the bundled byte-identical schema is used.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path, PurePosixPath

from semquill.domain.profile import TEIProfile
from semquill.profiles.capabilities import (
    CATALOGUES,
    CONSTRUCTION_LABELS,
    UNSUPPORTED_CONSTRUCTIONS,
    catalogue_for_schema,
    check_profile,
)
from semquill.profiles.loader import ProfileError, profile_from_dict, profile_to_dict

PROFILE_FILE, SCHEMA_FILE, README_FILE = "profile.json", "schema.rng", "README.md"
ALLOWED = {PROFILE_FILE, SCHEMA_FILE, README_FILE}
REQUIRED = {PROFILE_FILE, SCHEMA_FILE}
MAX_ENTRY_BYTES = 2 * 1024 * 1024
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)  # deterministic archives

_PROFILE_KEYS = {"id", "version", "label", "description", "schema", "rules",
                 "annotation_contract", "identifiers"}
_RULE_KEYS = {"id", "annotation_type", "label", "description", "element", "construction",
              "attributes", "semantics"}
_ATTRIBUTE_KEYS = {"required", "label", "description", "fixed", "datatype"}


class PackageError(ValueError):
    """A profile package cannot be exported or imported."""


def export_package(profile: TEIProfile, path: str | Path) -> Path:
    """Write a self-contained, deterministic package; refuses invalid profiles."""
    issues = check_profile(profile)
    if issues:
        raise PackageError("the profile cannot be exported:\n" + "\n".join(map(str, issues)))
    data = profile_to_dict(profile, SCHEMA_FILE, explicit=True)
    entries = {
        PROFILE_FILE: (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        SCHEMA_FILE: Path(profile.schema_path).read_bytes(),
        README_FILE: _readme(profile).encode("utf-8"),
    }
    path = Path(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, entries[name])
    path.write_bytes(buffer.getvalue())
    return path


def read_package(path: str | Path) -> TEIProfile:
    """Validate a profile completely and return it (not activated).

    ``path`` is a ZIP package, a profile ``*.json`` or the ``*.rng`` schema it uses."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _read_profile_file(path)
    if suffix == ".rng":
        return _read_profile_file(_profile_for_schema(path))
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError(f"{path.name}: not a readable profile package (ZIP): {exc}") from exc
    with archive:
        files = _read_entries(archive, path.name)
    data = _parse_profile(files[PROFILE_FILE], PROFILE_FILE)
    if data.get("schema") != SCHEMA_FILE:
        raise PackageError(f"{PROFILE_FILE} must reference {SCHEMA_FILE!r} as its schema "
                           f"(found {data.get('schema')!r}); external schemas are not resolved")
    return _validated(data, files[SCHEMA_FILE], SCHEMA_FILE, PROFILE_FILE)


def _read_profile_file(path: Path) -> TEIProfile:
    """A profile JSON whose schema is a Relax NG file in the same directory."""
    data = _parse_profile(_read_file(path), path.name)
    schema = data.get("schema")
    if (not isinstance(schema, str) or schema in ("", ".", "..")
            or "/" in schema or "\\" in schema or ":" in schema):
        raise PackageError(f"{path.name}: 'schema' must name a Relax NG file in the same "
                           f"directory (found {schema!r})")
    return _validated(data, _read_file(path.parent / schema), schema, path.name)


def _profile_for_schema(schema: Path) -> Path:
    """The single profile JSON next to ``schema`` that references it."""
    if not schema.is_file():
        raise PackageError(f"{schema.name}: file not found")
    matches = []
    for candidate in sorted(schema.parent.glob("*.json")):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("schema") == schema.name and "rules" in data:
            matches.append(candidate)
    if len(matches) != 1:
        found = ", ".join(m.name for m in matches) or "none"
        raise PackageError(
            f"{schema.name}: a Relax NG schema alone is not a profile. Import the profile JSON "
            f"that references it, or keep exactly one such JSON in the same directory "
            f"(found: {found}).")
    return matches[0]


def _read_file(path: Path) -> bytes:
    try:
        if path.stat().st_size > MAX_ENTRY_BYTES:
            raise PackageError(f"{path.name} is too large")
        return path.read_bytes()
    except OSError as exc:
        raise PackageError(f"{path.name}: cannot be read: {exc}") from exc


def _parse_profile(raw: bytes, where: str) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError(f"{where} is not valid JSON: {exc}") from exc
    _check_keys(data, where)
    return data


def _validated(data: dict, schema: bytes, schema_name: str, where: str) -> TEIProfile:
    _check_constructions(data)
    digest = hashlib.sha256(schema).hexdigest()
    catalogue = next((c for c in CATALOGUES if c.sha256 == digest), None)
    if catalogue is None:
        raise PackageError(
            f"{schema_name} is not a supported schema. Custom profiles must use the bundled "
            "TEI subset schema; other Relax NG schemas cannot be verified against the TEI "
            "generator in this version.")
    try:
        # The bundled copy of the (byte-identical) schema is used, so nothing
        # from the package is written to disk.
        profile = profile_from_dict(data, catalogue.schema_path, where=where)
    except ProfileError as exc:
        raise PackageError(str(exc)) from exc
    issues = check_profile(profile)
    if issues:
        raise PackageError("the profile is outside the supported subset:\n"
                           + "\n".join(map(str, issues)))
    return profile


def _read_entries(archive: zipfile.ZipFile, name: str) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for info in archive.infolist():
        entry = info.filename
        pure = PurePosixPath(entry)
        if ("\\" in entry or pure.is_absolute() or ".." in pure.parts or len(pure.parts) != 1
                or ":" in entry):
            raise PackageError(f"{name}: unsafe or nested path in package: {entry!r}")
        if info.is_dir() or (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise PackageError(f"{name}: unexpected directory or link in package: {entry!r}")
        if entry not in ALLOWED:
            raise PackageError(f"{name}: unexpected file in package: {entry!r} "
                               f"(allowed: {', '.join(sorted(ALLOWED))})")
        if entry in files:
            raise PackageError(f"{name}: duplicate entry {entry!r}")
        if info.file_size > MAX_ENTRY_BYTES:
            raise PackageError(f"{name}: {entry} is too large")
        files[entry] = archive.read(info)
    missing = REQUIRED - set(files)
    if missing:
        raise PackageError(f"{name}: missing required file(s): {', '.join(sorted(missing))}")
    return files


def _check_keys(data, where: str = PROFILE_FILE) -> None:
    if not isinstance(data, dict):
        raise PackageError(f"{where}: expected a JSON object")
    unknown = set(data) - _PROFILE_KEYS
    if unknown:
        raise PackageError(f"{where}: unsupported key(s) {sorted(unknown)}")
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise PackageError(f"{where}: 'rules' must be a list")
    for rule in rules:
        if not isinstance(rule, dict):
            raise PackageError(f"{where}: each rule must be an object")
        rid = rule.get("id", "?")
        unknown = set(rule) - _RULE_KEYS
        if unknown:
            raise PackageError(f"annotation type {rid!r}: unsupported key(s) {sorted(unknown)}")
        attributes = rule.get("attributes", {})
        if not isinstance(attributes, dict):
            raise PackageError(f"annotation type {rid!r}: 'attributes' must be an object")
        for attr, spec in attributes.items():
            if not isinstance(spec, dict):
                raise PackageError(f"annotation type {rid!r}, @{attr}: expected an object")
            unknown = set(spec) - _ATTRIBUTE_KEYS
            if unknown:
                raise PackageError(f"annotation type {rid!r}, @{attr}: unsupported key(s) "
                                   f"{sorted(unknown)}")


def _check_constructions(data: dict) -> None:
    for rule in data["rules"]:
        construction = rule.get("construction", "inline-span")
        if construction in CONSTRUCTION_LABELS:
            continue
        rid = rule.get("id", "?")
        known = UNSUPPORTED_CONSTRUCTIONS.get(construction)
        reason = f" ({known})" if known else ""
        raise PackageError(
            f"annotation type {rid!r}: construction {construction!r} is not supported{reason}. "
            f"Supported: {', '.join(CONSTRUCTION_LABELS)}.")


def collision(active: TEIProfile, incoming: TEIProfile, builtin_ids: set[str]) -> str | None:
    """Why ``incoming`` may not replace ``active``; None if it may."""
    if incoming.id in builtin_ids:
        return (f"the identifier {incoming.id!r} belongs to a built-in profile; a customised "
                "profile needs its own identifier")
    if (incoming.id, incoming.version) == (active.id, active.version) and \
            profile_to_dict(incoming, "s") != profile_to_dict(active, "s"):
        return (f"a different profile {incoming.id!r} version {incoming.version} is already "
                "active; change the identifier or the version")
    return None


def _readme(profile: TEIProfile) -> str:
    catalogue = catalogue_for_schema(profile.schema_path)
    lines = [f"# {profile.display_name}", "",
             profile.description or "TEI annotation profile for SemQuill.", "",
             f"- Identifier: `{profile.id}`", f"- Version: {profile.version}",
             f"- Schema: `{SCHEMA_FILE}` ({catalogue.name if catalogue else 'unknown'})", "",
             "## Annotation types", ""]
    if profile.categorised:  # legacy profiles keep their README unchanged
        lines[-2:-2] = [f"- Annotation contract: version {profile.contract} (every type "
                        "declares its category)", ""]
        lines += ["| Label | Category | TEI element | Attributes | Description |",
                  "|---|---|---|---|---|"]
    else:
        lines += ["| Label | TEI element | Attributes | Description |", "|---|---|---|---|"]
    for rule in profile.rules:
        attrs = ", ".join(f"`@{a.name}`" + (" (required)" if a.required else "")
                          for a in rule.attributes) or "none"
        category = f" {rule.category or 'unclassified'} |" if profile.categorised else ""
        lines.append(f"| {rule.display_label} |{category} `{rule.element}` | {attrs} | "
                     f"{rule.description or ''} |")
    lines += ["", "## Limitations", "",
              "All annotation types use the *inline span* construction: a contiguous span of "
              "one paragraph wrapped in one TEI element. Spans may nest but not cross. "
              "Empty elements, block-level structures, critical apparatus and header metadata "
              "are not supported. Attribute values are validated by Relax NG when the "
              "annotated document is validated.", "",
              "Import this package with *Profiles → Import profile package…*. "
              "Do not edit the files by hand: the package is checked on import.", ""]
    return "\n".join(lines)
