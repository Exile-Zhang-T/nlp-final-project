"""Validated, immutable snapshots of capability skills stored in Git."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Mapping

from jsonschema import Draft202012Validator


SAFE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?$")
_MANIFEST_PATH = re.compile(
    r"^skills/([a-z0-9-]+)/([a-z0-9-]+)/manifest\.json$"
)
_IMPROVEMENT_CATEGORIES = {
    "steps",
    "context",
    "failure_coverage",
    "safety",
    "applicability",
}


class RegistryError(ValueError):
    """The canonical skill registry is malformed or internally inconsistent."""


_VARIANT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "path", "models", "tools"],
    "properties": {
        "id": {"type": "string", "pattern": SAFE_ID.pattern},
        "path": {"type": "string", "minLength": 1},
        "models": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "tools": {"type": "array", "items": {"type": "string", "minLength": 1}},
    },
}

_MANIFEST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version",
        "id",
        "name",
        "version",
        "status",
        "summary",
        "owners",
        "task_families",
        "tools",
        "applies_when",
        "does_not_apply_when",
        "variants",
        "provenance",
    ],
    "properties": {
        "schema_version": {"const": 1},
        "id": {"type": "string", "pattern": SAFE_ID.pattern},
        "name": {"type": "string", "minLength": 1},
        "version": {"type": "string", "pattern": SEMVER.pattern},
        "status": {"enum": ["draft", "active", "deprecated"]},
        "summary": {"type": "string", "minLength": 1},
        "owners": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "task_families": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "tools": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "applies_when": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "does_not_apply_when": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
        "variants": {"type": "array", "items": _VARIANT_SCHEMA},
        "provenance": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source_skills", "experiments", "evidence"],
            "properties": {
                "source_skills": {
                    "type": "array",
                    "items": {"type": "string", "pattern": SAFE_ID.pattern},
                },
                "experiments": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                },
                "evidence": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                },
            },
        },
        "improvements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["category", "evidence"],
                "properties": {
                    "category": {"enum": sorted(_IMPROVEMENT_CATEGORIES)},
                    "evidence": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}

_CASES_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "cases"],
    "properties": {
        "schema_version": {"const": 1},
        "cases": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "description"],
                "properties": {
                    "id": {"type": "string", "pattern": SAFE_ID.pattern},
                    "description": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}


def _reject(message: str) -> None:
    raise RegistryError(message)


def _validate(schema: dict, value, label: str) -> None:
    errors = sorted(
        Draft202012Validator(schema).iter_errors(value),
        key=lambda item: str(list(item.path)),
    )
    if errors:
        error = errors[0]
        _reject(f"{label}: {list(error.path)}: {error.message}")


def _safe_text_path(path: str) -> str:
    value = PurePosixPath(path)
    if (
        not path
        or "\\" in path
        or value.is_absolute()
        or str(value) != path
        or any(part in {"", ".", ".."} for part in value.parts)
    ):
        _reject(f"invalid registry path: {path!r}")
    return path


def _digest(files: Mapping[str, str]) -> str:
    rows = [
        [path, hashlib.sha256(files[path].encode("utf-8")).hexdigest()]
        for path in sorted(files)
    ]
    return hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class SkillVariant:
    id: str
    path: str
    models: tuple[str, ...]
    tools: tuple[str, ...]
    body: str


@dataclass(frozen=True)
class CapabilitySkill:
    id: str
    name: str
    version: str
    status: str
    summary: str
    owners: tuple[str, ...]
    task_families: tuple[str, ...]
    tools: tuple[str, ...]
    applies_when: tuple[str, ...]
    does_not_apply_when: tuple[str, ...]
    body: str
    variants: tuple[SkillVariant, ...]
    manifest: dict = field(repr=False)
    digest: str
    eval_cases: tuple[dict, ...]
    improvements: tuple[dict, ...] = ()


@dataclass(frozen=True)
class SkillSnapshot:
    commit: str
    source: str
    digest: str
    skills: tuple[CapabilitySkill, ...]
    files: dict[str, str] = field(repr=False)

    def to_dict(self) -> dict:
        return {
            "schema_version": 1,
            "commit": self.commit,
            "source": self.source,
            "digest": self.digest,
            "files": dict(self.files),
        }

    @classmethod
    def from_dict(cls, value: dict) -> "SkillSnapshot":
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            _reject("unsupported snapshot cache")
        files = value.get("files")
        if not isinstance(files, dict) or not all(
            isinstance(path, str) and isinstance(text, str)
            for path, text in files.items()
        ):
            _reject("invalid snapshot cache files")
        snapshot = load_registry(
            files,
            commit=value.get("commit", ""),
            source=value.get("source", "cache"),
        )
        if snapshot.digest != value.get("digest"):
            _reject("snapshot cache digest mismatch")
        return snapshot


def load_registry(
    files: Mapping[str, str],
    *,
    commit: str,
    source: str = "working-tree",
) -> SkillSnapshot:
    """Validate registry text from a working tree or an immutable Git tree."""
    if not isinstance(commit, str) or not commit:
        _reject("registry commit must be nonempty")
    clean_files: dict[str, str] = {}
    for raw_path, text in files.items():
        if not isinstance(raw_path, str) or not isinstance(text, str):
            _reject("registry files must map text paths to text")
        path = _safe_text_path(raw_path)
        if not path.startswith("skills/"):
            continue
        clean_files[path] = text

    manifests: list[tuple[str, str, str]] = []
    for path in sorted(clean_files):
        match = _MANIFEST_PATH.fullmatch(path)
        if match:
            manifests.append((path, match.group(1), match.group(2)))

    skills: list[CapabilitySkill] = []
    seen_ids: set[str] = set()
    for manifest_path, domain, directory_id in manifests:
        prefix = f"skills/{domain}/{directory_id}/"
        try:
            value = json.loads(clean_files[manifest_path])
        except json.JSONDecodeError as exc:
            _reject(f"{manifest_path}: invalid JSON: {exc}")
        _validate(_MANIFEST_SCHEMA, value, manifest_path)
        capability_id = value["id"]
        if capability_id != directory_id:
            _reject(
                f"{manifest_path}: manifest id {capability_id!r} "
                f"does not match directory {directory_id!r}"
            )
        if capability_id in seen_ids:
            _reject(f"duplicate capability id: {capability_id}")
        seen_ids.add(capability_id)

        body_path = prefix + "SKILL.md"
        body = clean_files.get(body_path, "").strip()
        if not body:
            _reject(f"{capability_id}: SKILL.md is required")

        eval_path = prefix + "evals/cases.json"
        eval_cases: tuple[dict, ...] = ()
        if value["status"] == "active":
            if eval_path not in clean_files:
                _reject(
                    f"{capability_id}: active skill requires evaluation cases"
                )
            try:
                cases = json.loads(clean_files[eval_path])
            except json.JSONDecodeError as exc:
                _reject(f"{eval_path}: invalid JSON: {exc}")
            _validate(_CASES_SCHEMA, cases, eval_path)
            case_ids = [item["id"] for item in cases["cases"]]
            if len(case_ids) != len(set(case_ids)):
                _reject(f"{eval_path}: duplicate case id")
            eval_cases = tuple(cases["cases"])
        elif eval_path in clean_files:
            try:
                cases = json.loads(clean_files[eval_path])
            except json.JSONDecodeError as exc:
                _reject(f"{eval_path}: invalid JSON: {exc}")
            _validate(_CASES_SCHEMA, cases, eval_path)
            eval_cases = tuple(cases["cases"])

        variants: list[SkillVariant] = []
        variant_ids: set[str] = set()
        for variant in value["variants"]:
            variant_id = variant["id"]
            if variant_id in variant_ids:
                _reject(f"{capability_id}: duplicate variant {variant_id}")
            variant_ids.add(variant_id)
            variant_path = prefix + _safe_text_path(variant["path"])
            if variant_path not in clean_files:
                _reject(
                    f"{capability_id}: variant file is missing: {variant['path']}"
                )
            variants.append(
                SkillVariant(
                    id=variant_id,
                    path=variant["path"],
                    models=tuple(variant["models"]),
                    tools=tuple(variant["tools"]),
                    body=clean_files[variant_path].strip(),
                )
            )

        skill_files = {
            path: clean_files[path]
            for path in clean_files
            if path.startswith(prefix)
        }
        skills.append(
            CapabilitySkill(
                id=capability_id,
                name=value["name"],
                version=value["version"],
                status=value["status"],
                summary=value["summary"],
                owners=tuple(value["owners"]),
                task_families=tuple(value["task_families"]),
                tools=tuple(value["tools"]),
                applies_when=tuple(value["applies_when"]),
                does_not_apply_when=tuple(value["does_not_apply_when"]),
                body=body,
                variants=tuple(variants),
                manifest=value,
                digest=_digest(skill_files),
                eval_cases=eval_cases,
                improvements=tuple(value.get("improvements", ())),
            )
        )

    return SkillSnapshot(
        commit=commit,
        source=source,
        digest=_digest(clean_files),
        skills=tuple(sorted(skills, key=lambda item: item.id)),
        files=clean_files,
    )


def read_registry_files(root: str | Path) -> dict[str, str]:
    """Read a canonical registry from a worktree without following links."""
    base = Path(root).resolve()
    skills_root = base / "skills"
    if not skills_root.exists():
        return {}
    if skills_root.is_symlink() or not skills_root.is_dir():
        _reject("skills root must be a real directory")
    files: dict[str, str] = {}
    for path in sorted(skills_root.rglob("*")):
        if path.is_symlink():
            _reject(f"registry symlink rejected: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(base).as_posix()
        try:
            files[relative] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            _reject(f"{relative}: registry text must be UTF-8: {exc}")
    return files
