"""The agent's action space.

Assignment requirement 2.3 asks for a specific set of capabilities: internet
search, file operations, code writing/testing/execution, and version control.
This module provides them behind one small interface.

The design choice worth stating: tools are **objects in a registry**, not
branches in a chain of ``if`` statements. That matters because

* the model prompt is generated from the registry, so a new tool is described
  to the model automatically and cannot drift out of sync with the code;
* policy (allow-lists, "needs network", "needs human approval") attaches to the
  tool rather than being scattered through the agent loop;
* a deployment can mount a different registry without editing the loop.

Every tool declares a :class:`ToolPolicy`. The loop consults it before running
anything, which is what makes the sandbox and the human-in-the-loop seam
enforceable in one place instead of case by case.
"""

from __future__ import annotations

from . import diagnostics as diag

import hashlib
import html
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Protocol, Sequence

from .errors import SandboxError, ToolNotPermitted, WorkspaceEscape
from .sandbox import DEFAULT_TIMEOUT_SEC, MAX_TIMEOUT_SEC, Sandbox
from .workspace import Workspace

MAX_READ_BYTES = 32 * 1024
"""Ceiling on what ``read_file`` will put in the conversation.

32 KB is about 8k tokens once. That is a generous document and a tiny data
file -- which is the distinction this exists to draw. Overridable with
``AGENTEVO_MAX_READ_BYTES`` for a deployment that knows better.
"""

MAX_INLINE_WRITE_CHARS = 6000
"""Largest file chunk a single model action may carry.

The provider completion limit is shared by reasoning, the action envelope and
the payload. Keeping one write bounded turns a likely truncated JSON reply into
a normal sequence of ``append_file`` actions.
"""


def max_read_bytes() -> int:
    """The ceiling, honouring the environment override."""
    import os

    raw = os.environ.get("AGENTEVO_MAX_READ_BYTES", "").strip()
    if not raw:
        return MAX_READ_BYTES
    try:
        value = int(raw)
    except ValueError:
        return MAX_READ_BYTES
    return value if value > 0 else MAX_READ_BYTES


# ---------------------------------------------------------------------------
# context and result
# ---------------------------------------------------------------------------
@dataclass
class ToolContext:
    """Everything a tool is allowed to know about its surroundings."""

    agent_name: str
    workspace: Workspace
    sandbox: Sandbox
    allow_network: bool = False
    allow_git_push: bool = False
    timeout_sec: float = DEFAULT_TIMEOUT_SEC
    #: Called by ``ask_user``. Provided by the caller (console, scripted, or a
    #: bot bridge); ``None`` means no human is attached.
    ask_human: Callable[[str], str] | None = None
    #: Whether the attached channel reaches anyone. A channel can be present
    #: and still have nobody listening, which is the default in the evaluation
    #: harness; an unattended question must be reported as a failure rather
    #: than answered with a canned line.
    human_available: bool = True
    #: Called by ``post_message`` to reach the rest of the team.
    broadcast: Callable[[str], None] | None = None
    #: Called by ``post_message`` when the target is a *named member* rather
    #: than the room. Takes ``(target, content)`` and returns a status string
    #: such as ``accepted`` or ``queued``. ``None`` means this run has no
    #: mailbox, and a direct message is refused rather than silently broadcast.
    direct_message: Callable[[str, str], str] | None = None
    #: The shared task board, for ``task_board``. Four callables rather than
    #: the ``Team`` object itself, so a tool never holds the whole team: the
    #: board is what an agent may influence, and everything else on ``Team``
    #: (roster, other members' mail) is not.
    #:
    #: ``None`` for any of them means that action is refused with a reason,
    #: rather than silently doing nothing.
    board_list: Callable[[], str] | None = None
    board_claim: Callable[[str], str] | None = None
    board_settle: Callable[[str, bool], str] | None = None
    board_add: Callable[[str, str, list[str]], str] | None = None
    #: Publish a task's result as named fields, so a downstream task can read it
    #: without depending on the chat window.
    board_result: Callable[[str, dict[str, str]], str] | None = None
    #: Repository root the git tool may act on. ``None`` disables git writes.
    repo_root: Path | None = None
    #: Search backend injected by the caller; ``None`` disables web search.
    search: "SearchBackend | None" = None
    #: Host-side URL reader injected by the caller; ``None`` disables fetch.
    fetch: "FetchBackend | None" = None
    extra: dict = field(default_factory=dict)


@dataclass
class ToolResult:
    ok: bool
    output: str = ""
    error: str | None = None

    @staticmethod
    def success(output: str) -> "ToolResult":
        return ToolResult(ok=True, output=output)

    @staticmethod
    def failure(error: str) -> "ToolResult":
        return ToolResult(ok=False, error=error)


@dataclass(frozen=True)
class ToolPolicy:
    """Declarative rules the loop enforces before a tool runs."""

    needs_network: bool = False
    needs_human: bool = False
    writes_externally: bool = False
    requires_repo: bool = False


class Tool(Protocol):
    name: str
    summary: str
    policy: ToolPolicy

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:  # pragma: no cover
        ...


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
def _describe(tool: Tool) -> str:
    return f"  {tool.name:14s} {tool.summary}"


class ToolRegistry:
    """Holds the tools an agent may call and renders their prompt section."""

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool name: {tool.name!r}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def tools(self) -> list[Tool]:
        return [self._tools[name] for name in self.names()]

    def describe(self) -> str:
        return "Available tools:\n" + "\n".join(_describe(t) for t in self.tools())

    def run(self, name: str, args: dict, ctx: ToolContext) -> ToolResult:
        """Dispatch one call, enforcing policy first."""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.failure(
                f"unknown tool {name!r}; available: {', '.join(self.names())}"
            )

        policy = tool.policy
        if policy.needs_network and not ctx.allow_network:
            return ToolResult.failure(
                f"{name} needs network access, which is disabled for this run"
            )
        if policy.writes_externally and not ctx.allow_git_push:
            return ToolResult.failure(
                f"{name} writes outside the workspace, which is disabled for this run"
            )
        if policy.requires_repo and ctx.repo_root is None:
            return ToolResult.failure(f"{name} needs a git repository but none is configured")
        if policy.needs_human and ctx.ask_human is None:
            return ToolResult.failure(
                f"{name} needs a human channel but none is attached to this run"
            )
        if policy.needs_human and not ctx.human_available:
            return ToolResult.failure(
                f"{name} needs a human channel, but the one attached to this run "
                "reports that nobody is listening"
            )

        try:
            return tool.run(args, ctx)
        except WorkspaceEscape as exc:
            diag.failure("tool_execution", exc, tool=name, args=args)
            return ToolResult.failure(str(exc))
        except SandboxError as exc:
            diag.failure("tool_execution", exc, tool=name, args=args)
            return ToolResult.failure(f"sandbox refused: {exc}")
        except ToolNotPermitted as exc:
            diag.failure("tool_execution", exc, tool=name, args=args)
            return ToolResult.failure(f"refused: {exc}")
        except FileNotFoundError as exc:
            diag.failure("tool_execution", exc, tool=name, args=args)
            return ToolResult.failure(str(exc))
        except Exception as exc:  # a broken tool must not kill the run
            diag.failure("tool_execution", exc, tool=name, args=args)
            return ToolResult.failure(f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# filesystem
# ---------------------------------------------------------------------------
class WriteFileTool:
    name = "write_file"
    summary = 'args: {"path": "...", "content": "..."}'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        path = str(args.get("path", "")).strip()
        if not path:
            return ToolResult.failure("write_file needs a non-empty 'path'")
        content = str(args.get("content", ""))
        if len(content) > MAX_INLINE_WRITE_CHARS:
            return ToolResult.failure(
                f"write_file content exceeds the {MAX_INLINE_WRITE_CHARS}-character "
                "chunk limit; split it with append_file"
            )
        ctx.workspace.write(path, content)
        return ToolResult.success(f"wrote {len(content.encode('utf-8'))} bytes to {path}")


class AppendFileTool:
    name = "append_file"
    summary = 'args: {"path": "...", "content": "..."} - append a bounded chunk'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        path = str(args.get("path", "")).strip()
        if not path:
            return ToolResult.failure("append_file needs a non-empty 'path'")
        content = str(args.get("content", ""))
        if not content:
            return ToolResult.failure("append_file needs non-empty 'content'")
        if len(content) > MAX_INLINE_WRITE_CHARS:
            return ToolResult.failure(
                f"append_file content exceeds the {MAX_INLINE_WRITE_CHARS}-character "
                "chunk limit; split it into smaller chunks"
            )
        ctx.workspace.append(path, content)
        return ToolResult.success(
            f"appended {len(content.encode('utf-8'))} bytes to {path}"
        )


class ReadFileTool:
    """Read a small file into the conversation.

    ``read_file`` looks free and is not: whatever it returns is appended to the
    message history and **re-sent with every later call in the same task**. A
    176 KB CSV is roughly 44k tokens, so reading one costs 44k × the number of
    remaining calls. Measured in a three-agent map-reduce run: one agent read a
    CSV this way and spent 168,711 tokens; its peer wrote code and spent 8,860.
    Both were correct, which is why the cost is so easy to miss.

    So there is a ceiling, and the refusal names the alternative. The ceiling is
    generous for prose and far too small for a data file, which is exactly the
    distinction that matters: process data with code, read documents with eyes.
    """

    name = "read_file"
    summary = (
        'args: {"path": "..."} - small files only (a large file is refused; '
        "use run_python to process data files)"
    )
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        path = str(args.get("path", "")).strip()
        if not path:
            return ToolResult.failure("read_file needs a non-empty 'path'")
        try:
            size = ctx.workspace.size(path)
        except FileNotFoundError as exc:
            return ToolResult.failure(str(exc))
        limit = max_read_bytes()
        if size > limit:
            return ToolResult.failure(
                f"{path} is {size} bytes, over the {limit}-byte "
                "read_file limit. Its contents would be re-sent with every "
                "later call in this task. Use run_python to load and process "
                "it, or search_files to find the part you need."
            )
        return ToolResult.success(ctx.workspace.read(path))


class ListFilesTool:
    name = "list_files"
    summary = 'args: {"path": "."}'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        path = str(args.get("path", ".")).strip() or "."
        listing = ctx.workspace.list(path)
        return ToolResult.success("\n".join(listing) if listing else "(empty)")


class DeleteFileTool:
    name = "delete_file"
    summary = 'args: {"path": "..."}'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        path = str(args.get("path", "")).strip()
        if not path:
            return ToolResult.failure("delete_file needs a non-empty 'path'")
        removed = ctx.workspace.delete(path)
        return ToolResult.success(f"deleted {path}" if removed else f"{path} did not exist")


class SearchFilesTool:
    name = "search_files"
    summary = 'args: {"pattern": "...", "path": "."} -> matching lines'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        pattern = str(args.get("pattern", ""))
        if not pattern:
            return ToolResult.failure("search_files needs a 'pattern'")
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            return ToolResult.failure(f"invalid pattern: {exc}")

        scope = str(args.get("path", ".")).strip() or "."
        hits: list[str] = []
        for relative in ctx.workspace.list(scope):
            try:
                text = ctx.workspace.read(relative)
            except (FileNotFoundError, WorkspaceEscape, UnicodeDecodeError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    hits.append(f"{relative}:{number}: {line.strip()[:160]}")
                    if len(hits) >= 50:
                        return ToolResult.success("\n".join(hits) + "\n(truncated at 50)")
        return ToolResult.success("\n".join(hits) if hits else "(no matches)")


# ---------------------------------------------------------------------------
# code execution
# ---------------------------------------------------------------------------
class RunCommandTool:
    name = "run_command"
    summary = 'args: {"argv": ["python", "-c", "..."], "timeout": 30}'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        argv = args.get("argv")
        if not isinstance(argv, list) or not argv:
            return ToolResult.failure("run_command needs a non-empty 'argv' list")
        argv = [str(part) for part in argv]

        timeout = args.get("timeout", ctx.timeout_sec)
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            return ToolResult.failure("'timeout' must be a number")
        timeout = max(1.0, min(timeout, MAX_TIMEOUT_SEC))

        result = ctx.sandbox.run(
            argv, workspace_root=ctx.workspace.root, timeout=timeout
        )
        body = (
            f"[{result.backend}] exit={result.exit_code} in {result.duration_sec:.2f}s\n"
            f"{result.combined}"
        )
        if result.truncated:
            body += "\n[output truncated]"
        return ToolResult(ok=result.ok, output=body, error=None if result.ok else body)


class RunPythonTool:
    """Convenience wrapper so the model does not have to build an argv by hand."""

    name = "run_python"
    summary = 'args: {"code": "print(1+1)"} or {"path": "script.py"}'
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        python = getattr(ctx.sandbox, "python_executable", "/usr/local/bin/python")
        code = args.get("code")
        if code is None:
            path = str(args.get("path", "")).strip()
            if not path:
                return ToolResult.failure("run_python needs 'code' or 'path'")
            # Validate the path through the guard, but hand the *relative* path
            # to the interpreter. Every backend runs with the workspace as its
            # working directory, whereas a host-absolute path means nothing
            # inside a container -- passing one made every execution fail under
            # the Docker backend while working fine under the subprocess one.
            resolved = ctx.workspace.path_of(path)
            relative = resolved.relative_to(ctx.workspace.root.resolve()).as_posix()
            argv = [python, relative]
        else:
            argv = [python, "-c", str(code)]
        result = ctx.sandbox.run(
            argv, workspace_root=ctx.workspace.root, timeout=ctx.timeout_sec
        )
        body = f"exit={result.exit_code} in {result.duration_sec:.2f}s\n{result.combined}"
        return ToolResult(ok=result.ok, output=body, error=None if result.ok else body)


# ---------------------------------------------------------------------------
# web search
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str = ""
    summary: str = ""
    content: str = ""
    date: str = ""
    site_name: str = ""
    authority: int = -1


@dataclass(frozen=True)
class FetchedPage:
    url: str
    title: str
    content: str

    def as_dict(self) -> dict[str, str]:
        return {
            "url": self.url,
            "title": self.title,
            "content": self.content,
        }


class SearchBackend(Protocol):
    def search(self, query: str, *, limit: int = 5) -> list[SearchHit]:  # pragma: no cover
        ...


class FetchBackend(Protocol):
    def fetch(self, url: str) -> FetchedPage:  # pragma: no cover
        ...


class NullSearchBackend:
    """Used when no backend is configured: answers honestly instead of guessing."""

    def search(self, query: str, *, limit: int = 5) -> list[SearchHit]:
        raise SandboxError(
            "no web-search backend is configured for this run; "
            "wire one in ToolContext.search to enable retrieval"
        )


@dataclass
class FixtureSearchBackend:
    """Deterministic canned results, so tests never touch the network."""

    results: dict[str, list[SearchHit]] = field(default_factory=dict)
    default: list[SearchHit] = field(default_factory=list)

    def search(self, query: str, *, limit: int = 5) -> list[SearchHit]:
        for key, hits in self.results.items():
            if key.lower() in query.lower():
                return hits[:limit]
        return self.default[:limit]


@dataclass
class DuckDuckGoBackend:
    """Key-free HTML search. Real retrieval, no vendor account needed.

    Chosen as the default real backend because the assignment forbids OpenAI
    and Anthropic APIs and no search key is distributed. It is deliberately
    small: one POST, one regex pass. Anything more elaborate belongs behind the
    same ``SearchBackend`` interface.
    """

    endpoint: str = "https://lite.duckduckgo.com/lite/"
    timeout: float = 15.0

    #: The live lite page writes single-quoted attributes and puts ``href``
    #: *before* ``class``. This parser originally demanded
    #: ``class="result-link"`` in double quotes, first -- so against the real
    #: endpoint it matched nothing and ``search()`` returned ``[]`` for every
    #: query. The offline fixture did not catch it because it had been written
    #: to the parser's expectations rather than captured from the site.
    #: Both attribute orders and either quote style are accepted now.
    _ROW = re.compile(
        r"<a\b(?=[^>]*\bclass=['\"]result-link['\"])"
        r"[^>]*?\bhref=['\"](?P<url>[^'\"]+)['\"][^>]*>(?P<title>.*?)</a>",
        re.S | re.I,
    )
    _SNIPPET = re.compile(
        r"class=['\"]result-snippet['\"][^>]*>(?P<text>.*?)</td>", re.S | re.I
    )
    _TAGS = re.compile(r"<[^>]+>")

    def search(self, query: str, *, limit: int = 5) -> list[SearchHit]:
        import httpx

        response = httpx.post(
            self.endpoint,
            data={"q": query},
            headers={"User-Agent": "agentevo/0.1 (+educational project)"},
            timeout=self.timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
        return self.parse(response.text, limit=limit)

    def parse(self, page: str, *, limit: int = 5) -> list[SearchHit]:
        """Turn a result page into hits.

        Split out from ``search`` so the parsing is testable without a network
        call. Before this existed, the only real search backend in the project
        was referenced by no test, no harness path and no demo -- requirement
        2.3's "internet search" was mapped to a class nothing ever ran, and the
        fixture backend used by every recorded experiment never touched this
        code at all.
        """

        snippets = [
            _clean_html(match.group("text")) for match in self._SNIPPET.finditer(page)
        ]
        hits: list[SearchHit] = []
        for index, match in enumerate(self._ROW.finditer(page)):
            if len(hits) >= limit:
                break
            hits.append(
                SearchHit(
                    title=_clean_html(match.group("title")),
                    url=html.unescape(match.group("url")),
                    snippet=snippets[index] if index < len(snippets) else "",
                )
            )
        return hits


def _clean_html(raw: str) -> str:
    return html.unescape(DuckDuckGoBackend._TAGS.sub("", raw)).strip()


class WebSearchTool:
    name = "web_search"
    summary = 'args: {"query": "..."} -> titles, urls and snippets'
    policy = ToolPolicy(needs_network=True)

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.failure("web_search needs a 'query'")
        limit = int(args.get("limit", 5) or 5)
        backend = ctx.search or NullSearchBackend()
        hits = backend.search(query, limit=max(1, min(limit, 20)))
        if not hits:
            return ToolResult.success(f"no results for {query!r}")
        full_blocks = []
        for index, hit in enumerate(hits, start=1):
            metadata = [f"{index}. {hit.title}", f"   URL: {hit.url}"]
            if hit.date:
                metadata.append(f"   Published: {hit.date}")
            if hit.site_name:
                metadata.append(f"   Site: {hit.site_name}")
            if hit.authority >= 0:
                metadata.append(f"   Authority: {hit.authority} (authority={hit.authority})")
            if hit.snippet:
                metadata.append(f"   Snippet: {hit.snippet}")
            if hit.summary:
                metadata.append(f"   Summary: {hit.summary}")
            if hit.content:
                metadata.append("   Retrieved page content:\n" + hit.content)
            block = "\n".join(metadata)
            full_blocks.append(block)
        evidence_path = _store_evidence(
            ctx,
            "search",
            f"Query: {query}\n\n" + "\n\n".join(full_blocks),
        )
        compact = []
        for index, hit in enumerate(hits[:5], start=1):
            lines = [
                f"{index}. {hit.title}",
                f"   URL: {hit.url}",
            ]
            if hit.date:
                lines.append(f"   Published: {hit.date}")
            if hit.authority >= 0:
                lines.append(f"   Authority: {hit.authority} (authority={hit.authority})")
            if hit.summary:
                lines.append(f"   Summary: {hit.summary[:600]}")
            elif hit.snippet:
                lines.append(f"   Snippet: {hit.snippet[:600]}")
            compact.append("\n".join(lines))
        body = (
            f"Evidence file: {evidence_path}\n"
            "Read that file when full page text is required.\n\n"
            + "\n\n".join(compact)
        )
        return ToolResult.success(body[:3_800])


class WebFetchTool:
    name = "fetch_url"
    summary = 'args: {"url": "..."} -> readable Markdown page content'
    policy = ToolPolicy(needs_network=True)

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        url = str(args.get("url", "")).strip()
        if not url:
            return ToolResult.failure("fetch_url needs a 'url'")
        backend = ctx.fetch
        if backend is None:
            return ToolResult.failure("fetch_url has no host fetch backend configured")
        page = backend.fetch(url)
        evidence_path = _store_evidence(
            ctx,
            "fetch",
            f"# {page.title or 'Untitled'}\nURL: {page.url}\n\n{page.content}",
        )
        preview = page.content[:1_200]
        return ToolResult.success(
            f"Title: {page.title or '(untitled)'}\nURL: {page.url or url}\n"
            f"Evidence file: {evidence_path}\nRead it for the full page.\n\n"
            f"Preview:\n{preview}"
        )


def _store_evidence(ctx: ToolContext, kind: str, content: str) -> str:
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    relative = f".agentevo-research/{kind}-{digest}.md"
    ctx.workspace.write(relative, content)
    return relative


# ---------------------------------------------------------------------------
# version control
# ---------------------------------------------------------------------------
class GitTool:
    """Commit and (optionally) push, via the sandbox, inside a repo root."""

    name = "git"
    summary = (
        'args: {"action": "status|add|commit|log|push", "message": "...", '
        '"paths": ["..."]}'
    )
    #: ``writes_externally`` is deliberately absent: push is gated by an
    #: explicit per-run flag checked inside ``run``, so read-only git actions
    #: stay usable while the one irreversible action stays opt-in.
    policy = ToolPolicy(requires_repo=True)

    _READ_ONLY = frozenset({"status", "log", "diff", "branch"})
    _ALLOWED = frozenset({"status", "log", "diff", "branch", "add", "commit", "push"})

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action not in self._ALLOWED:
            return ToolResult.failure(
                f"unsupported git action {action!r}; allowed: {sorted(self._ALLOWED)}"
            )
        if action == "push" and not ctx.allow_git_push:
            return ToolResult.failure("git push is disabled for this run")
        if ctx.repo_root is None:
            return ToolResult.failure("no repository is configured for this run")

        argv = self.build_argv(action, args)
        result = ctx.sandbox.run(
            argv, workspace_root=ctx.repo_root, timeout=ctx.timeout_sec
        )
        body = f"$ {self._render(argv)}\n{result.combined}"
        return ToolResult(ok=result.ok, output=body, error=None if result.ok else body)

    @staticmethod
    def build_argv(action: str, args: dict) -> list[str]:
        argv = ["git", action]
        if action == "commit":
            message = str(args.get("message", "")).strip() or "agent commit"
            argv += ["-m", message]
        elif action == "add":
            paths = args.get("paths") or ["-A"]
            argv += [str(part) for part in paths]
        elif action == "log":
            argv += ["--oneline", "-n", str(args.get("limit", 10))]
        elif action == "push":
            argv += ["origin", str(args.get("branch", "HEAD"))]
        return argv

    @staticmethod
    def _render(argv: Sequence[str]) -> str:
        return " ".join(argv)


# ---------------------------------------------------------------------------
# coordination tools
# ---------------------------------------------------------------------------
class AskUserTool:
    """Human-in-the-loop: pause and put a question to the human."""

    name = "ask_user"
    summary = 'args: {"question": "...", "options": ["a", "b"]}'
    policy = ToolPolicy(needs_human=True)

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        question = str(args.get("question", "")).strip()
        if not question:
            return ToolResult.failure("ask_user needs a 'question'")
        options = args.get("options") or []
        if options:
            rendered = "\n".join(f"  {i}. {opt}" for i, opt in enumerate(options, 1))
            question = f"{question}\n{rendered}"
        assert ctx.ask_human is not None  # guaranteed by the registry's policy check
        answer = ctx.ask_human(question)
        return ToolResult.success(f"human answered: {answer}")


class SubmitArtifactTool:
    name = "submit_artifact"
    summary = 'Register a deliverable: title plus exactly one of path (existing workspace file), content (text), upstream_id (accepted dependency artifact). target optionally gives the portable package path. Optional format: md/txt/py/json/csv/js/html/css/yaml/toml. Host allocates IDs, versions, storage and manifests.'
    policy = ToolPolicy()
    def run(self, args, ctx):
        submit = ctx.extra.get("submit_artifact")
        if submit is None: return ToolResult.failure("artifact registration is unavailable outside goal tasks")
        return ToolResult.success(json.dumps(submit(**args), ensure_ascii=False))


class ReadHumanMessageTool:
    name = "read_human_message"
    summary = 'Read a group message or attachment by message_id, optional file_id, offset and limit (max 8192 characters).'
    policy = ToolPolicy()
    def run(self, args, ctx):
        reader = ctx.extra.get("read_human_message")
        if reader is None: return ToolResult.failure("group message reader unavailable")
        pages = (args["message_id"], args.get("offset", 0), args.get("limit", 8192))
        selection = {"file_id": args["file_id"]} if "file_id" in args else {}
        return ToolResult.success(json.dumps(reader(*pages, **selection), ensure_ascii=False))


class ReadMessageTool:
    name = "read_message"
    summary = 'Read an authorized message attachment: {"message_id":"...","channel":"room|private","offset":0,"limit":8192}'
    policy = ToolPolicy()
    def run(self, args, ctx):
        reader = ctx.extra.get("read_message")
        if reader is None: return ToolResult.failure("message reader unavailable")
        return ToolResult.success(json.dumps(reader(args.get("channel", "room"), args["message_id"],
            args.get("offset",0), args.get("limit",8192)), ensure_ascii=False))


class PostMessageTool:
    """Talk to the team: the room when ``target`` is ``team``, private otherwise.

    Requirement 2.1 names *both* topologies, so one tool has to cover both and
    the distinction has to be real. Before this was fixed, ``target`` was only
    used as a label: ``target="engineer"`` broadcast to everybody while
    claiming to be addressed to one member. A message that says "to you" and
    reaches everyone is worse than no private channel at all, because the
    sender cannot tell the difference from the tool result.
    """

    name = "post_message"
    summary = (
        'args: {"content": "...", "target": "team|agent-name"} '
        '- "team" broadcasts to the shared room; a member name sends privately'
    )
    policy = ToolPolicy()

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        content = str(args.get("content", "")).strip()
        if not content:
            return ToolResult.failure("post_message needs 'content'")
        target = str(args.get("target", "team")).strip() or "team"

        if target in {"team", "room", "*"}:
            if ctx.broadcast is None:
                return ToolResult.failure("this run has no team channel attached")
            ctx.broadcast(f"[{ctx.agent_name} -> team] {content}")
            return ToolResult.success("posted to team")

        if ctx.direct_message is None:
            return ToolResult.failure(
                "this run has no mailbox attached, so a private message cannot "
                "be delivered. Post to 'team' instead, or run with a mailbox."
            )
        if target == ctx.agent_name:
            return ToolResult.failure("cannot send a private message to yourself")
        try:
            status = ctx.direct_message(target, content)
        except Exception as exc:  # an unknown or full mailbox must not kill the run
            return ToolResult.failure(f"private message to {target!r} failed: {exc}")
        return ToolResult.success(f"private message to {target}: {status}")


# ---------------------------------------------------------------------------
# default sets
# ---------------------------------------------------------------------------

class TaskBoardTool:
    """The shared task board, from inside an agent.

    Requirement 2.1 asks for **autonomous delegation**, and until this existed
    the board was reachable only by the Lead: an agent could be *given* work but
    could not see what else was outstanding, could not take a task off the
    queue, and could not hand one on. That is the same defect this project has
    now recorded three times -- a capability that exists in the core and has no
    path an agent can walk: the durable mailbox, the private-message target, and
    this. The common cause is that tests drove the library directly, so nothing
    ever asked "can the *model* reach it".

    Four actions, deliberately few:

    * ``list`` -- what is open and what is blocked, so an agent can coordinate.
    * ``claim`` -- take one of those tasks, if it is still there.
    * ``complete`` / ``release`` -- settle it, honestly. ``release`` exists
      because "I could not do this" has to be expressible; otherwise the only
      way to give a task back is to lie about finishing it.
    * ``add`` -- hand work on. The task lands open, so anyone may take it,
      which is what makes this a queue rather than a private todo list.

    A task's *revision* is deliberately not part of this interface. Readers that
    hold a snapshot need it (the orchestrator does, and uses it); a model
    saying "I'll take that one" does not, and asking it to round-trip a version
    number would produce conflicts it cannot tell apart from "someone beat me
    to it".
    """

    name = "task_board"
    summary = (
        'args: {"action": "list|claim|complete|release|add|result", '
        '"task_id": "task-3", "title": "...", "details": "...", '
        '"depends_on": ["task-1"], "result": {"revenue": "12.34"}} - see and '
        "move work on the shared board; 'result' publishes named fields a "
        "downstream task can read without relying on the chat"
    )
    policy = ToolPolicy()

    ACTIONS = ("list", "claim", "complete", "release", "add")

    def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).strip().lower() or "list"
        if action not in self.ACTIONS + ("result",):
            return ToolResult.failure(
                f"unknown action {action!r}; expected one of {list(self.ACTIONS)}"
            )

        if action == "list":
            if ctx.board_list is None:
                return ToolResult.failure("this run has no task board attached")
            return ToolResult.success(ctx.board_list())

        if action == "add":
            if ctx.board_add is None:
                return ToolResult.failure("this run has no task board attached")
            title = str(args.get("title", "")).strip()
            if not title:
                return ToolResult.failure("add needs a 'title'")
            deps = [str(item) for item in (args.get("depends_on") or [])]
            try:
                return ToolResult.success(
                    ctx.board_add(title, str(args.get("details", "")), deps)
                )
            except Exception as exc:  # a refused hand-off must not kill the run
                return ToolResult.failure(f"could not add the task: {exc}")

        task_id = str(args.get("task_id", "")).strip()
        # A run may only touch the work item it was handed. Ownership alone is
        # not enough: a single agent owns every task on the board, so it can
        # otherwise "complete its own" task 2 while working on task 1 -- which
        # is exactly what happened, and the scheduler then failed to claim a
        # task that was already done.
        current = str(ctx.extra.get("board_task_id") or "")
        if current and task_id and task_id != current:
            return ToolResult.failure(
                f"you are working on {current}; {task_id} is not yours to touch "
                "in this run"
            )
        if current and not task_id:
            task_id = current
        # A result may omit the id: the agent can only publish for a task it
        # holds, and it usually does not know the board's id for it.
        if not task_id and action != "result":
            return ToolResult.failure(f"{action} needs a 'task_id'")

        if action == "claim":
            if ctx.board_claim is None:
                return ToolResult.failure("this run has no task board attached")
            try:
                return ToolResult.success(ctx.board_claim(task_id))
            except Exception as exc:
                # "Someone else has it" is a normal answer, not a crash: the
                # model should read it and pick a different task.
                return ToolResult.failure(f"could not claim {task_id}: {exc}")

        if action == "result":
            if ctx.board_result is None:
                return ToolResult.failure("this run has no task board attached")
            payload = args.get("result")
            if not isinstance(payload, dict) or not payload:
                return ToolResult.failure(
                    "result needs a 'result' object, e.g. {\"revenue\": \"12.34\"}"
                )
            try:
                return ToolResult.success(ctx.board_result(task_id, payload))
            except Exception as exc:
                return ToolResult.failure(f"could not publish {task_id}: {exc}")

        if ctx.board_settle is None:
            return ToolResult.failure("this run has no task board attached")
        try:
            return ToolResult.success(ctx.board_settle(task_id, action == "complete"))
        except Exception as exc:
            return ToolResult.failure(f"could not {action} {task_id}: {exc}")


def default_tools(*, with_execution: bool = True, with_web: bool = False) -> ToolRegistry:
    """The tool set an ordinary teammate gets.

    Execution is on by default because 2.3 requires it and the sandbox is the
    thing that makes it safe. Web search is off by default because it needs a
    network backend that the deployment must supply.
    """
    tools: list[Tool] = [
        WriteFileTool(),
        AppendFileTool(),
        ReadFileTool(),
        ListFilesTool(),
        DeleteFileTool(),
        SearchFilesTool(),
        AskUserTool(),
        PostMessageTool(),
        ReadMessageTool(),
        ReadHumanMessageTool(),
        SubmitArtifactTool(),
        TaskBoardTool(),
    ]
    if with_execution:
        tools += [RunCommandTool(), RunPythonTool(), GitTool()]
    if with_web:
        tools.extend((WebSearchTool(), WebFetchTool()))
    return ToolRegistry(tools)


def tool_inventory() -> list[dict]:
    """Machine-readable description, used by the report and diagnostics."""
    registry = default_tools(with_web=True)
    return [
        {
            "name": tool.name,
            "summary": tool.summary,
            "needs_network": tool.policy.needs_network,
            "needs_human": tool.policy.needs_human,
            "writes_externally": tool.policy.writes_externally,
        }
        for tool in registry.tools()
    ]


def render_tools_json() -> str:
    return json.dumps(tool_inventory(), indent=2, ensure_ascii=False)
