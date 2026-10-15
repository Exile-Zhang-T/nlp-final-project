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
from .scenario import EvolverFanout, Scenario, build_scenario
from .tasks import TASKS, TaskSpec, load_dev_set
from .team import Delivery, Member, Task, Team
from .workspace import Workspace, WorkspaceRegistry

__all__ = [
    "Agent",
    "AgentMemory",
    "AgentResult",
    "Action",
    "Aggregate",
    "DeepSeekLLM",
    "Delivery",
    "DistillOutcome",
    "Episode",
    "EvolverFanout",
    "Evolver",
    "LLM",
    "Lesson",
    "Member",
    "Message",
    "Metrics",
    "Orchestrator",
    "PlanStep",
    "Recalled",
    "RuleLLM",
    "RunRecord",
    "Scenario",
    "ScriptedLLM",
    "Skill",
    "TASKS",
    "Task",
    "TaskSpec",
    "Team",
    "ToolInvocation",
    "Workspace",
    "WorkspaceRegistry",
    "build_scenario",
    "lesson_weight",
    "load_dev_set",
    "parse_action",
]

__version__ = "0.1.0"
