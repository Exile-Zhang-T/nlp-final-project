"""agentevo -- an evolutionary multi-agent collaboration core.

Public surface, grouped by concern:

* isolation  : :class:`~agentevo.workspace.Workspace`, :class:`~agentevo.workspace.WorkspaceRegistry`
* coordination: :class:`~agentevo.team.Team`
* memory     : :class:`~agentevo.memory.AgentMemory`, :class:`~agentevo.memory.Lesson`
* evolution  : :class:`~agentevo.evolution.Evolver`
* execution  : :class:`~agentevo.agent.Agent`, :class:`~agentevo.orchestrator.Orchestrator`
* models     : :class:`~agentevo.llm.ScriptedLLM`, :class:`~agentevo.llm.RuleLLM`, :class:`~agentevo.llm.DeepSeekLLM`
* accounting : :class:`~agentevo.metrics.Metrics`
"""

from .agent import Agent, AgentResult, ToolInvocation
from .evolution import DistillOutcome, Evolver
from .hitl import (
    Answer,
    ApprovalPolicy,
    ConsoleChannel,
    HumanChannel,
    Question,
    RecordingChannel,
    ScriptedChannel,
    UnavailableChannel,
)
from .llm import Action, DeepSeekLLM, LLM, Message, RuleLLM, ScriptedLLM, parse_action
from .memory import (
    AgentMemory,
    Episode,
    Lesson,
    Recalled,
    Skill,
    lesson_weight,
)
from .metrics import Aggregate, Metrics, RunRecord
from .orchestrator import Orchestrator, PlanStep
from .room import Participant, Room, RoomMessage
from .sandbox import (
    DockerSandbox,
    ExecResult,
    Sandbox,
    SubprocessSandbox,
    choose_sandbox,
    describe_backends,
)
from .scenario import EvolverFanout, Scenario, build_scenario
from .tasks import TASKS, TaskSpec, load_dev_set
from .team import Delivery, Member, Task, Team
from .tools import (
    AskUserTool,
    FixtureSearchBackend,
    GitTool,
    PostMessageTool,
    RunCommandTool,
    RunPythonTool,
    SearchBackend,
    SearchHit,
    Tool,
    ToolContext,
    ToolPolicy,
    ToolRegistry,
    ToolResult,
    WebSearchTool,
    default_tools,
    tool_inventory,
)
from .workspace import Workspace, WorkspaceRegistry

__all__ = [
    "Agent",
    "AgentMemory",
    "AgentResult",
    "Action",
    "Aggregate",
    "Answer",
    "ApprovalPolicy",
    "AskUserTool",
    "ConsoleChannel",
    "DeepSeekLLM",
    "Delivery",
    "DockerSandbox",
    "DistillOutcome",
    "Episode",
    "ExecResult",
    "EvolverFanout",
    "Evolver",
    "FixtureSearchBackend",
    "GitTool",
    "HumanChannel",
    "LLM",
    "Lesson",
    "Member",
    "Message",
    "Metrics",
    "Orchestrator",
    "Participant",
    "PlanStep",
    "PostMessageTool",
    "Question",
    "Recalled",
    "RecordingChannel",
    "Room",
    "RoomMessage",
    "RuleLLM",
    "RunCommandTool",
    "RunPythonTool",
    "RunRecord",
    "Sandbox",
    "Scenario",
    "ScriptedLLM",
    "ScriptedChannel",
    "SearchBackend",
    "SearchHit",
    "Skill",
    "SubprocessSandbox",
    "TASKS",
    "Task",
    "TaskSpec",
    "Team",
    "ToolInvocation",
    "Tool",
    "ToolContext",
    "ToolPolicy",
    "ToolRegistry",
    "ToolResult",
    "UnavailableChannel",
    "WebSearchTool",
    "Workspace",
    "WorkspaceRegistry",
    "build_scenario",
    "choose_sandbox",
    "default_tools",
    "describe_backends",
    "lesson_weight",
    "load_dev_set",
    "parse_action",
    "tool_inventory",
]

__version__ = "0.1.0"
