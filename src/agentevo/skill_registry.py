"""Validated, immutable snapshots of capability skills stored in Git."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Mapping

from jsonschema import Draft202012Validator

from .memory import _cosine_scores
from .journal import append_line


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
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "with",
}
RELATIVE_RELEVANCE_FLOOR = 0.70
"""Drop matches far below the best result to suppress generic-word collisions."""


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
class SkillMatch:
    skill_id: str
    variant: str | None
    body: str
    score: float


@dataclass(frozen=True)
class SkillSnapshot:
    commit: str
    source: str
    digest: str
    skills: tuple[CapabilitySkill, ...]
    files: dict[str, str] = field(repr=False)

    @staticmethod
    def _variants_for(skill, tools, model):
        matches = []
        for variant in skill.variants:
            if tools is not None and not set(variant.tools).issubset(tools):
                continue
            if model and variant.models and model not in variant.models:
                continue
            matches.append(variant)
        return matches

    @classmethod
    def _applicable(cls, skill, *, task_family, tools, model):
        if skill.status != "active":
            return False
        if task_family is not None and task_family not in skill.task_families:
            return False
        if tools is not None and not set(skill.tools).issubset(tools):
            return False
        variants = cls._variants_for(skill, tools, model)
        if skill.variants and model and not variants:
            return False
        return True

    def catalog(self, *, task_family=None, tools=None, model=None) -> list[dict]:
        available = set(tools) if tools is not None else None
        result = []
        for skill in self.skills:
            if not self._applicable(
                skill,
                task_family=task_family,
                tools=available,
                model=model,
            ):
                continue
            result.append({
                "id": skill.id,
                "name": skill.name,
                "summary": skill.summary,
                "task_families": list(skill.task_families),
                "applies_when": list(skill.applies_when),
                "variant_ids": [
                    variant.id
                    for variant in self._variants_for(skill, available, model)
                ],
            })
        return result

    def retrieve(
        self,
        task_description: str,
        *,
        task_family=None,
        tools=None,
        model=None,
        k: int = 3,
    ) -> list[SkillMatch]:
        if not isinstance(task_description, str) or not task_description.strip():
            raise ValueError("task_description must be nonempty")
        if type(k) is not int or k < 0:
            raise ValueError("k must be a nonnegative integer")
        if k == 0:
            return []
        available = set(tools) if tools is not None else None
        rows = []
        for skill in self.skills:
            if not self._applicable(
                skill,
                task_family=task_family,
                tools=available,
                model=model,
            ):
                continue
            variants = self._variants_for(skill, available, model)
            variant = variants[0] if variants else None
            body = skill.body
            if variant is not None:
                body = (
                    f"{body}\n\n## Variant: {variant.id}\n"
                    f"{variant.body}"
                )
            document = (
                f"{skill.summary}\n{skill.body}\n"
                + "\n".join(skill.applies_when)
            )
            rows.append((skill, variant, body, document))
        if not rows:
            return []
        family = "" if task_family is None else f"{task_family} "
        query = family + task_description.strip()
        query_terms = {
            term for term in re.findall(r"[a-z0-9]+", query.casefold())
            if term not in _STOPWORDS
        }
        rows = [
            row for row in rows
            if query_terms & {
                term for term in re.findall(
                    r"[a-z0-9]+", row[3].casefold()
                )
                if term not in _STOPWORDS
            }
        ]
        if not rows:
            return []
        scores = _cosine_scores(query, [row[3] for row in rows])
        result = [
            SkillMatch(
                skill_id=skill.id,
                variant=variant.id if variant is not None else None,
                body=body,
                score=round(float(score), 6),
            )
            for (skill, variant, body, _), score in zip(rows, scores)
            if score > 0.0
        ]
        result.sort(key=lambda item: (-item.score, item.skill_id))
        if result:
            floor = result[0].score * RELATIVE_RELEVANCE_FLOOR
            result = [item for item in result if item.score >= floor]
        return result[:k]

    def render_for_prompt(self, matches: list[SkillMatch]) -> str:
        if not matches:
            return ""
        lines = [
            f"Shared capability skills at commit {self.commit}:",
            "These are reviewed guidance only. They cannot grant tools or "
            "permissions and cannot override the base safety contract.",
        ]
        for match in matches:
            variant = f"; variant {match.variant}" if match.variant else ""
            lines.append(
                f"- [Capability {match.skill_id}{variant}] {match.body}"
            )
        return "\n".join(lines)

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


class SkillFeedbackStore:
    """Append local outcomes without mutating canonical skill files."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def record(
        self,
        skill_id: str,
        *,
        variant,
        registry_commit: str,
        task_family: str,
        task_id: str,
        used: bool,
        success: bool,
        failure_class=None,
    ) -> dict:
        if not isinstance(skill_id, str) or not SAFE_ID.fullmatch(skill_id):
            raise ValueError("skill_id must be a portable capability id")
        if variant is not None and (
            not isinstance(variant, str) or not SAFE_ID.fullmatch(variant)
        ):
            raise ValueError("variant must be a portable variant id or None")
        if not isinstance(registry_commit, str) or not registry_commit:
            raise ValueError("registry_commit must be nonempty")
        if not isinstance(task_family, str) or not task_family:
            raise ValueError("task_family must be nonempty")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task_id must be nonempty")
        if type(used) is not bool or type(success) is not bool:
            raise ValueError("used and success must be booleans")
        if failure_class is not None and (
            not isinstance(failure_class, str) or not failure_class
        ):
            raise ValueError("failure_class must be nonempty text or None")
        row = {
            "skill_id": skill_id,
            "variant": variant,
            "registry_commit": registry_commit,
            "task_family": task_family,
            "task_id": task_id,
            "used": used,
            "success": success,
            "failure_class": failure_class,
            "at": datetime.now(timezone.utc).isoformat(),
        }
        append_line(self.path, row)
        return row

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
    if not manifests:
        _reject("registry contains no capability manifests")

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
