"""Framework-owned project assembly and integration checks from artifact IDs."""
import hashlib
import json
import re
import uuid
from dataclasses import asdict
from pathlib import PurePosixPath
from .workspace import Workspace
from .sandbox import DockerSandbox
from .protocol import obj, S, loads

ASSEMBLY = obj({
    "action": {"const": "assemble_project"},
    "files": {"type": "array", "minItems": 1, "maxItems": 200,
        "items": obj({"artifact_id": S, "destination": S}, ["artifact_id", "destination"])},
    "checks": {"type": "array", "maxItems": 3, "items": obj({
        "purpose": S, "argv": {"type": "array", "minItems": 1, "maxItems": 40, "items": S}}, ["purpose", "argv"])},
    "run_instructions": S,
}, ["action", "files", "checks", "run_instructions"])


def assembly_context(goal, catalog, records, pinned_checks):
    """Show Lead short, observed command lines alongside the registered files."""
    commands = {}
    for task_id, record in records.items():
        observed = []
        for invocation in record.get("execution") or []:
            if invocation.get("tool") != "run_command" or not invocation.get("ok"):
                continue
            argv = invocation.get("args", {}).get("argv")
            if (isinstance(argv, list) and argv and all(isinstance(arg, str) for arg in argv)
                    and sum(map(len, argv)) <= 240 and argv not in observed):
                observed.append(argv)
        if observed:
            commands[task_id] = observed[-8:]
    return {
        "goal": goal,
        "catalog": [{k: v for k, v in entry.items() if k != "content"} for entry in catalog.values()],
        "successful_workspace_commands": commands,
        "pinned_checks": pinned_checks,
    }


def _check_destination(name, selected):
    parts = PurePosixPath(name).parts
    if (not parts or name != str(PurePosixPath(name)) or "\\" in name
        or name.startswith("/") or any(p in {".", ".."} or
        re.search(r'[<>:"|?*\x00-\x1f]', p) or p.endswith((".", " ")) or
        p.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(10)],*[f"LPT{i}" for i in range(10)]} for p in parts)):
        raise ValueError("invalid project destination")
    folded = name.casefold()
    if any(folded == n.casefold() or folded.startswith(n.casefold()+"/") or n.casefold().startswith(folded+"/") for n in selected):
        raise ValueError("project destination collision")


def stage_review_project(workspace, prefix, upstream):
    """Materialize the named inputs in their delivery layout, without guessing versions."""
    replaced = {entry.get("replaces") for entry in upstream.values()}
    named = {}
    for ident, entry in upstream.items():
        path = entry.get("project_path")
        if ident in replaced or not path:
            continue
        if path in named and named[path]["sha256"] == entry["sha256"]:
            continue
        try:
            _check_destination(path, named)
        except ValueError as exc:
            # Input snapshots remain individually accessible through the catalog.
            return {"error": f"{path}: {exc}", "artifact_id": ident}
        named[path] = entry
    if not named:
        return None
    root = f"{prefix}/project"
    for path, entry in named.items():
        workspace.write(f"{root}/{path}", entry["content"])
    return {"root": root, "files": list(named)}


def assemble(root, proposal, catalog, sandbox_factory=DockerSandbox):
    loads(json.dumps(proposal), ASSEMBLY)
    selected = {}
    manifest = []
    for item in proposal["files"]:
        name = item["destination"]
        _check_destination(name, selected)
        entry = catalog[item["artifact_id"]]
        if entry.get("project_path") and entry["project_path"] != name:
            raise ValueError(f"registered project path for {item['artifact_id']} is {entry['project_path']}")
        content = entry["content"]
        if hashlib.sha256(content.encode()).hexdigest() != entry["sha256"]:
            raise ValueError("artifact integrity failure")
        selected[name] = content
        manifest.append({**item, "sha256":entry["sha256"], "task_id":entry["task_id"]})
    # Code deliveries must have real integration checks, even if the model calls them documents.
    if any(PurePosixPath(n).suffix.lower() in {".py",".js",".ts",".sh",".c",".cpp",".java",".go",".rs"} for n in selected) and not proposal["checks"]:
        raise ValueError("code project requires integration checks")
    attempt = root / "integration" / uuid.uuid4().hex
    workspace = Workspace("integration", attempt / "project")
    for name, content in selected.items(): workspace.write(name, content)
    evidence = []
    if proposal["checks"]:
        with sandbox_factory() as sandbox:
            for check in proposal["checks"]:
                result = sandbox.run(check["argv"], workspace_root=workspace.root, timeout=120)
                evidence.append({"purpose":check["purpose"], **asdict(result)})
                if not result.ok: break
    # Checks may create caches, but may not rewrite delivered source files.
    unchanged = all(workspace.read(n) == c for n,c in selected.items())
    passed = unchanged and all(e["ok"] for e in evidence)
    result = {"passed":passed, "files":manifest, "execution":evidence,
        "sources_unchanged":unchanged, "run_instructions":proposal["run_instructions"],
        "candidate":str(workspace.root)}
    (attempt / "verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result, selected


def publish(root, files, evidence):
    # Publish original verified snapshots, never test-generated cache files.
    output = root / "output"
    output.mkdir(exist_ok=True)
    project = Workspace("project", output / "project")
    for name, content in files.items(): project.write(name, content)
    (output / "manifest.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf-8")
    (output / "RUN.md").write_text(evidence["run_instructions"],encoding="utf-8")
    return project.root
