"""Tool tests: registry behaviour, policy enforcement, and each tool body."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from agentevo.hitl import ScriptedChannel
from agentevo.sandbox import SubprocessSandbox
from agentevo.tools import (
    AskUserTool,
    DuckDuckGoBackend,
    FetchedPage,
    FixtureSearchBackend,
    GitTool,
    ListFilesTool,
    PostMessageTool,
    ReadFileTool,
    RunCommandTool,
    RunPythonTool,
    SearchFilesTool,
    SearchHit,
    DeleteFileTool,
    ToolContext,
    ToolPolicy,
    ToolRegistry,
    ToolResult,
    WebFetchTool,
    WebSearchTool,
    WriteFileTool,
    default_tools,
    tool_inventory,
)
from agentevo.workspace import Workspace


@pytest.fixture()
def ctx(tmp_path: Path) -> ToolContext:
    ws = Workspace("tester", tmp_path / "ws")
    return ToolContext(agent_name="tester", workspace=ws, sandbox=SubprocessSandbox())


def via_registry(tool, args: dict, ctx: ToolContext) -> ToolResult:
    """Run one tool the way the agent loop does.

    Tools raise on failure; the registry is what turns an exception into a
    ``ToolResult`` the loop can record. Failure-path assertions therefore have
    to go through the registry, otherwise they are testing a contract nothing
    actually relies on.
    """
    return ToolRegistry([tool]).run(tool.name, args, ctx)


class _NeedsNetwork:
    name = "needs_net"
    summary = "requires network"
    policy = ToolPolicy(needs_network=True)

    def run(self, args, ctx):  # noqa: D102
        return ToolResult.success("reached the network")


class _NeedsHuman:
    name = "needs_human"
    summary = "requires a human"
    policy = ToolPolicy(needs_human=True)

    def run(self, args, ctx):  # noqa: D102
        return ToolResult.success("asked")


class _WritesExternally:
    name = "external"
    summary = "writes outside"
    policy = ToolPolicy(writes_externally=True)

    def run(self, args, ctx):  # noqa: D102
        return ToolResult.success("pushed")


class _NeedsRepo:
    name = "repo_only"
    summary = "requires a repo"
    policy = ToolPolicy(requires_repo=True)

    def run(self, args, ctx):  # noqa: D102
        return ToolResult.success("ran")


class _Explodes:
    name = "explodes"
    summary = "raises"
    policy = ToolPolicy()

    def run(self, args, ctx):  # noqa: D102
        raise RuntimeError("boom")


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
def test_registry_dispatches_to_the_named_tool(ctx: ToolContext) -> None:
    registry = ToolRegistry([WriteFileTool()])
    result = registry.run("write_file", {"path": "a.txt", "content": "hi"}, ctx)
    assert result.ok
    assert ctx.workspace.read("a.txt") == "hi"


def test_append_file_tool_creates_and_extends_without_rewriting(ctx: ToolContext) -> None:
    from agentevo.tools import AppendFileTool

    registry = ToolRegistry([AppendFileTool()])
    first = registry.run("append_file", {"path": "large.py", "content": "part1\n"}, ctx)
    second = registry.run("append_file", {"path": "large.py", "content": "part2\n"}, ctx)
    assert first.ok and second.ok
    assert ctx.workspace.read("large.py") == "part1\npart2\n"


def test_write_tools_reject_an_oversized_single_chunk(ctx: ToolContext) -> None:
    from agentevo.tools import AppendFileTool

    for tool in (WriteFileTool(), AppendFileTool()):
        result = via_registry(tool, {"path": "large.py", "content": "x" * 6001}, ctx)
        assert not result.ok
        assert "6000" in (result.error or "")
        assert "chunk" in (result.error or "")
    assert not ctx.workspace.exists("large.py")


def test_registry_rejects_a_duplicate_name() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        ToolRegistry([WriteFileTool(), WriteFileTool()])


def test_unknown_tool_lists_what_is_available(ctx: ToolContext) -> None:
    registry = ToolRegistry([WriteFileTool()])
    result = registry.run("nope", {}, ctx)
    assert not result.ok
    assert "unknown tool" in (result.error or "")
    assert "write_file" in (result.error or "")


def test_registry_describes_every_tool() -> None:
    text = default_tools(with_web=True).describe()
    for name in default_tools(with_web=True).names():
        assert name in text


def test_a_raising_tool_does_not_escape(ctx: ToolContext) -> None:
    registry = ToolRegistry([_Explodes()])
    result = registry.run("explodes", {}, ctx)
    assert not result.ok
    assert "RuntimeError" in (result.error or "")


# ---------------------------------------------------------------------------
# policy enforcement
# ---------------------------------------------------------------------------
def test_network_tool_is_blocked_without_opt_in(ctx: ToolContext) -> None:
    result = ToolRegistry([_NeedsNetwork()]).run("needs_net", {}, ctx)
    assert not result.ok and "network" in (result.error or "")


def test_network_tool_runs_once_opted_in(ctx: ToolContext) -> None:
    ctx.allow_network = True
    assert ToolRegistry([_NeedsNetwork()]).run("needs_net", {}, ctx).ok


def test_web_search_returns_a_bounded_evidence_pack(ctx: ToolContext) -> None:
    ctx.allow_network = True
    ctx.search = FixtureSearchBackend(
        default=[
            SearchHit(
                title="Official announcement",
                url="https://example.com/news",
                snippet="short",
                summary="A longer summary for the model.",
                content="# Page\n" + "verified body " * 30_000,
                date="2026-11-24T00:00:00+00:00",
                site_name="Example",
                authority=4,
            )
        ]
    )
    result = WebSearchTool().run({"query": "announcement"}, ctx)
    assert result.ok
    assert "https://example.com/news" in result.output
    assert "2026-11-24" in result.output
    assert "authority=4" in result.output
    assert "A longer summary for the model." in result.output
    assert "Evidence file:" in result.output
    assert len(result.output) < 4_000
    evidence_path = next(
        line.split("Evidence file: ", 1)[1]
        for line in result.output.splitlines()
        if line.startswith("Evidence file: ")
    )
    assert "verified body" in ctx.workspace.read(evidence_path)


def test_fetch_url_uses_the_host_backend(ctx: ToolContext) -> None:
    class Fetch:
        def fetch(self, url):
            return FetchedPage(url=url, title="Readable page", content="# Body")

    ctx.allow_network = True
    ctx.fetch = Fetch()
    result = WebFetchTool().run({"url": "https://example.com/page"}, ctx)
    assert result.ok
    assert "Readable page" in result.output
    assert "# Body" in result.output
    assert "Evidence file:" in result.output
    assert len(result.output) < 4_000


def test_human_tool_is_blocked_without_a_channel(ctx: ToolContext) -> None:
    result = ToolRegistry([_NeedsHuman()]).run("needs_human", {}, ctx)
    assert not result.ok and "human channel" in (result.error or "")


def test_human_tool_runs_with_a_channel(ctx: ToolContext) -> None:
    ctx.ask_human = lambda question: "yes"
    assert ToolRegistry([_NeedsHuman()]).run("needs_human", {}, ctx).ok


def test_external_write_is_blocked_by_default(ctx: ToolContext) -> None:
    result = ToolRegistry([_WritesExternally()]).run("external", {}, ctx)
    assert not result.ok and "outside the workspace" in (result.error or "")


def test_repo_tool_is_blocked_without_a_repo(ctx: ToolContext) -> None:
    result = ToolRegistry([_NeedsRepo()]).run("repo_only", {}, ctx)
    assert not result.ok and "git repository" in (result.error or "")


# ---------------------------------------------------------------------------
# filesystem tools
# ---------------------------------------------------------------------------
def test_write_requires_a_path(ctx: ToolContext) -> None:
    result = WriteFileTool().run({"content": "x"}, ctx)
    assert not result.ok and "path" in (result.error or "")


def test_read_reports_a_missing_file(ctx: ToolContext) -> None:
    result = via_registry(ReadFileTool(), {"path": "nope.txt"}, ctx)
    assert not result.ok


def test_list_and_delete(ctx: ToolContext) -> None:
    ctx.workspace.write("a.txt", "1")
    assert "a.txt" in ListFilesTool().run({}, ctx).output
    assert DeleteFileTool().run({"path": "a.txt"}, ctx).ok
    assert DeleteFileTool().run({"path": "a.txt"}, ctx).ok  # idempotent


def test_delete_requires_a_path(ctx: ToolContext) -> None:
    assert not DeleteFileTool().run({}, ctx).ok


def test_search_files_finds_lines(ctx: ToolContext) -> None:
    ctx.workspace.write("notes.md", "# Title\napple\nbanana\n")
    result = SearchFilesTool().run({"pattern": "ban"}, ctx)
    assert "notes.md:3" in result.output


def test_search_files_rejects_a_bad_pattern(ctx: ToolContext) -> None:
    assert not SearchFilesTool().run({"pattern": "([unclosed"}, ctx).ok


def test_search_files_reports_no_matches(ctx: ToolContext) -> None:
    ctx.workspace.write("a.txt", "nothing here")
    assert "(no matches)" in SearchFilesTool().run({"pattern": "zzz"}, ctx).output


def test_workspace_escape_is_reported_by_the_tool(ctx: ToolContext) -> None:
    result = via_registry(
        WriteFileTool(), {"path": "../../escape.txt", "content": "x"}, ctx
    )
    assert not result.ok
    assert "outside the workspace" in (result.error or "")


# ---------------------------------------------------------------------------
# execution tools
# ---------------------------------------------------------------------------
def test_run_command_needs_argv(ctx: ToolContext) -> None:
    assert not RunCommandTool().run({}, ctx).ok
    assert not RunCommandTool().run({"argv": "not-a-list"}, ctx).ok


def test_run_command_rejects_a_bad_timeout(ctx: ToolContext) -> None:
    result = RunCommandTool().run({"argv": ["python3", "-c", "pass"], "timeout": "soon"}, ctx)
    assert not result.ok and "number" in (result.error or "")


def test_run_python_with_inline_code(ctx: ToolContext) -> None:
    result = RunPythonTool().run({"code": "print(6*7)"}, ctx)
    assert result.ok and "42" in result.output


def test_run_python_with_a_file(ctx: ToolContext) -> None:
    ctx.workspace.write("s.py", "print('from file')\n")
    result = RunPythonTool().run({"path": "s.py"}, ctx)
    assert result.ok and "from file" in result.output


def test_run_python_needs_code_or_path(ctx: ToolContext) -> None:
    assert not RunPythonTool().run({}, ctx).ok


def test_run_python_reports_a_failing_program(ctx: ToolContext) -> None:
    result = RunPythonTool().run({"code": "raise SystemExit(2)"}, ctx)
    assert not result.ok and "exit=2" in result.output


# ---------------------------------------------------------------------------
# git tool
# ---------------------------------------------------------------------------
def test_git_argv_is_built_correctly() -> None:
    assert GitTool.build_argv("status", {}) == ["git", "status"]
    assert GitTool.build_argv("add", {}) == ["git", "add", "-A"]
    assert GitTool.build_argv("add", {"paths": ["a.md"]}) == ["git", "add", "a.md"]
    assert GitTool.build_argv("commit", {"message": "msg"}) == ["git", "commit", "-m", "msg"]
    assert GitTool.build_argv("log", {"limit": 3}) == ["git", "log", "--oneline", "-n", "3"]
    assert GitTool.build_argv("push", {}) == ["git", "push", "origin", "HEAD"]


def test_git_rejects_an_unsupported_action(ctx: ToolContext) -> None:
    ctx.repo_root = ctx.workspace.root
    result = GitTool().run({"action": "rebase"}, ctx)
    assert not result.ok and "unsupported" in (result.error or "")


def test_git_push_is_off_unless_opted_in(ctx: ToolContext) -> None:
    ctx.repo_root = ctx.workspace.root
    result = GitTool().run({"action": "push"}, ctx)
    assert not result.ok and "disabled" in (result.error or "")


def test_git_works_on_a_real_repository(ctx: ToolContext) -> None:
    root = ctx.workspace.root
    ctx.repo_root = root
    for argv in (
        ["git", "init"],
        ["git", "config", "user.email", "agent@example.test"],
        ["git", "config", "user.name", "Agent"],
    ):
        subprocess.run(argv, cwd=root, check=True, capture_output=True)
    ctx.workspace.write("a.md", "hello\n")

    assert GitTool().run({"action": "status"}, ctx).ok
    assert GitTool().run({"action": "add"}, ctx).ok
    commit = GitTool().run({"action": "commit", "message": "agent commit"}, ctx)
    assert commit.ok, commit.output
    log = GitTool().run({"action": "log"}, ctx)
    assert "agent commit" in log.output


# ---------------------------------------------------------------------------
# web search
# ---------------------------------------------------------------------------
def test_search_without_a_backend_fails_honestly(ctx: ToolContext) -> None:
    ctx.allow_network = True
    result = via_registry(WebSearchTool(), {"query": "anything"}, ctx)
    assert not result.ok
    assert "no web-search backend" in (result.error or "")


def test_search_requires_a_query(ctx: ToolContext) -> None:
    ctx.search = FixtureSearchBackend()
    assert not WebSearchTool().run({}, ctx).ok


def test_search_returns_formatted_hits(ctx: ToolContext) -> None:
    ctx.search = FixtureSearchBackend(
        results={"rrf": [SearchHit("A paper", "https://example.org/a", "about fusion")]}
    )
    result = WebSearchTool().run({"query": "rrf"}, ctx)
    assert result.ok
    assert "A paper" in result.output
    assert "https://example.org/a" in result.output


def test_search_reports_no_results(ctx: ToolContext) -> None:
    ctx.search = FixtureSearchBackend()
    assert "no results" in WebSearchTool().run({"query": "zzz"}, ctx).output


# ---------------------------------------------------------------------------
# coordination tools
# ---------------------------------------------------------------------------
def test_ask_user_forwards_the_question(ctx: ToolContext) -> None:
    channel = ScriptedChannel(replies=["use the second option"])
    ctx.ask_human = lambda question: channel.ask(
        __import__("agentevo.hitl", fromlist=["Question"]).Question(
            agent_name="tester", task_id="t", text=question
        )
    ).text
    result = AskUserTool().run({"question": "which source?", "options": ["a", "b"]}, ctx)
    assert result.ok
    assert "use the second option" in result.output
    assert "1. a" in channel.asked[0].text


def test_ask_user_requires_a_question(ctx: ToolContext) -> None:
    ctx.ask_human = lambda q: "yes"
    assert not AskUserTool().run({}, ctx).ok


def test_post_message_broadcasts(ctx: ToolContext) -> None:
    seen: list[str] = []
    ctx.broadcast = seen.append
    result = PostMessageTool().run({"content": "starting work"}, ctx)
    assert result.ok
    assert seen and "starting work" in seen[0]


def test_post_message_needs_a_channel(ctx: ToolContext) -> None:
    assert not PostMessageTool().run({"content": "hi"}, ctx).ok


def test_post_message_needs_content(ctx: ToolContext) -> None:
    ctx.broadcast = lambda text: None
    assert not PostMessageTool().run({}, ctx).ok


def test_post_message_to_a_named_member_is_private(ctx: ToolContext) -> None:
    """Requirement 2.1 wants private chat, not a private-looking broadcast."""
    seen: list[str] = []
    sent: list[tuple[str, str]] = []
    ctx.broadcast = seen.append
    ctx.direct_message = lambda target, content: (
        sent.append((target, content)) or "accepted"
    )

    result = PostMessageTool().run(
        {"content": "the format is service/endpoint/contract", "target": "engineer"}, ctx
    )
    assert result.ok
    assert sent == [("engineer", "the format is service/endpoint/contract")]
    assert seen == [], "a private message must not also go to the room"


def test_post_message_refuses_a_private_send_without_a_mailbox(
    ctx: ToolContext,
) -> None:
    """Silently broadcasting would be worse than failing: the sender could not tell."""
    seen: list[str] = []
    ctx.broadcast = seen.append
    result = PostMessageTool().run({"content": "psst", "target": "engineer"}, ctx)
    assert not result.ok
    assert "mailbox" in (result.error or "")
    assert seen == [], "the fallback must not leak the message to everyone"


def test_post_message_survives_an_unknown_recipient(ctx: ToolContext) -> None:
    def boom(target: str, content: str) -> str:
        raise KeyError(f"no member {target!r}")

    ctx.direct_message = boom
    result = PostMessageTool().run({"content": "hi", "target": "ghost"}, ctx)
    assert not result.ok
    assert "ghost" in (result.error or "")


def test_post_message_refuses_to_message_yourself(ctx: ToolContext) -> None:
    ctx.direct_message = lambda target, content: "accepted"
    result = PostMessageTool().run({"content": "note to self", "target": "tester"}, ctx)
    assert not result.ok


# ---------------------------------------------------------------------------
# inventory
# ---------------------------------------------------------------------------
def test_inventory_covers_requirement_2_3() -> None:
    """The four capability groups the assignment names must all be present."""
    names = {row["name"] for row in tool_inventory()}
    assert {"web_search"} <= names, "internet search and data retrieval"
    assert {"write_file", "read_file", "delete_file"} <= names, "file operations"
    assert {"run_command", "run_python"} <= names, "writing, testing and executing code"
    assert {"git"} <= names, "version control"


def test_inventory_flags_match_policies() -> None:
    rows = {row["name"]: row for row in tool_inventory()}
    assert rows["web_search"]["needs_network"] is True
    assert rows["ask_user"]["needs_human"] is True
    assert rows["write_file"]["needs_network"] is False


# ---------------------------------------------------------------------------
# the real search backend
#
# Requirement 2.3 maps "internet search and retrieval" to a class that no test,
# no harness path and no demo ever referenced: every recorded experiment used
# the fixture backend. Parsing is now separable from the network call so the
# real code path can be checked without one.
# ---------------------------------------------------------------------------
_DDG_PAGE = """
<html><body>
<table>
  <tr><td><a class="result-link" href="https://example.com/rrf">Reciprocal
      rank fusion &amp; you</a></td></tr>
  <tr><td class="result-snippet">RRF <b>combines</b> ranked lists.</td></tr>
  <tr><td><a class="result-link" href="https://example.org/second">Second hit</a></td></tr>
  <tr><td class="result-snippet">Another snippet.</td></tr>
  <tr><td><a class="result-link" href="https://example.net/third">Third</a></td></tr>
  <tr><td class="result-snippet">Third snippet.</td></tr>
</table>
</body></html>
"""

#: Copied from the markup ``https://lite.duckduckgo.com/lite/`` actually
#: returns: single-quoted attributes, and ``href`` **before** ``class``. This
#: is the shape that matters -- the parser used to require double quotes with
#: ``class`` first, matched nothing on a live query, and returned ``[]`` while
#: the fixture above (written to the parser's expectations) kept it green.
_DDG_PAGE_LIVE = """
<html><body>
  <table border="0">
    <tr>
      <td valign="top">1.&nbsp;</td>
      <td>
        <a rel="nofollow" href="https://learn.microsoft.com/azure/search/hybrid-search-ranking" class='result-link'>Hybrid Search Scoring (RRF) - Azure AI Search | Microsoft Learn</a>
      </td>
    </tr>
    <tr>
      <td>&nbsp;&nbsp;&nbsp;</td>
      <td class='result-snippet'>
        <b>Reciprocal</b> <b>Rank</b> <b>Fusion</b> (RRF) is an algorithm that evaluates search scores.
      </td>
    </tr>
    <tr>
      <td valign="top">2.&nbsp;</td>
      <td>
        <a rel="nofollow" href="https://www.elastic.co/docs/reference/reciprocal-rank-fusion" class='result-link'>Reciprocal rank fusion</a>
      </td>
    </tr>
    <tr>
      <td>&nbsp;&nbsp;&nbsp;</td>
      <td class='result-snippet'>RRF requires no tuning.</td>
    </tr>
  </table>
</body></html>
"""


def test_the_live_search_backend_parses_a_result_page() -> None:
    hits = DuckDuckGoBackend().parse(_DDG_PAGE, limit=5)
    assert [hit.url for hit in hits] == [
        "https://example.com/rrf",
        "https://example.org/second",
        "https://example.net/third",
    ]
    assert hits[0].title == "Reciprocal\n      rank fusion & you", (
        "titles are unescaped and stripped of tags; whitespace is left to the caller"
    )
    assert hits[0].snippet == "RRF combines ranked lists."
    assert hits[1].snippet == "Another snippet."


def test_the_live_search_backend_stops_at_the_limit() -> None:
    assert len(DuckDuckGoBackend().parse(_DDG_PAGE, limit=2)) == 2


def test_the_live_search_backend_survives_a_page_with_no_results() -> None:
    assert DuckDuckGoBackend().parse("<html><body>nothing here</body></html>") == []


def test_the_live_backend_and_the_fixture_are_interchangeable() -> None:
    """Both must satisfy the one interface the tool depends on."""
    for backend in (FixtureSearchBackend(), DuckDuckGoBackend()):
        assert callable(getattr(backend, "search", None))


def test_the_live_search_backend_reads_the_page_the_site_actually_serves() -> None:
    """Parsing must survive the real attribute order and quote style.

    Regression: the parser hard-coded ``class="result-link"`` in double quotes
    and required it before ``href``. The live endpoint writes single quotes and
    puts ``href`` first, so every real query parsed to ``[]`` -- the backend
    was dead on the wire while its own fixture stayed green.
    """
    hits = DuckDuckGoBackend().parse(_DDG_PAGE_LIVE, limit=5)
    assert [hit.url for hit in hits] == [
        "https://learn.microsoft.com/azure/search/hybrid-search-ranking",
        "https://www.elastic.co/docs/reference/reciprocal-rank-fusion",
    ]
    assert hits[0].title.startswith("Hybrid Search Scoring (RRF)")
    assert hits[0].snippet.startswith("Reciprocal Rank Fusion (RRF)")
    assert hits[1].snippet == "RRF requires no tuning."


def test_the_live_search_backend_accepts_both_attribute_orders() -> None:
    """The two shapes the site has served are both read, not just one.

    Pins the fix to "accept both" rather than "accept whichever the author's
    fixture happened to use": swapping the order or the quotes alone must not
    silently restore the empty-result bug.
    """
    one_line = (
        "<a href=\"https://a.example/x\" class=\"result-link\">A</a>"
        "<a class='result-link' href='https://b.example/y'>B</a>"
    )
    assert [hit.url for hit in DuckDuckGoBackend().parse(one_line)] == [
        "https://a.example/x",
        "https://b.example/y",
    ]


@pytest.mark.skipif(
    os.environ.get("AGENTEVO_LIVE_SEARCH") != "1",
    reason="set AGENTEVO_LIVE_SEARCH=1 to make a real network request",
)
def test_the_live_search_backend_reaches_the_network() -> None:
    """Opt-in only: the suite must stay offline and deterministic by default."""
    hits = DuckDuckGoBackend().search("reciprocal rank fusion", limit=3)
    assert hits, "a live search should return something"
    assert all(hit.url.startswith("http") for hit in hits)
