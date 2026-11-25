"""Exception types shared across the agentevo core.

Every failure the system can recover from has a dedicated type so callers can
distinguish "the agent did something wrong" from "the harness is broken".
"""


class AgentEvoError(Exception):
    """Base class for every error raised by this package."""


# --------------------------------------------------------------------------
# Workspace isolation
# --------------------------------------------------------------------------
class WorkspaceEscape(AgentEvoError):
    """A file operation tried to reach outside its agent's workspace root."""


# --------------------------------------------------------------------------
# Team coordination
# --------------------------------------------------------------------------
class TeamError(AgentEvoError):
    """Base class for team-related failures."""


class UnknownMember(TeamError):
    """The named member is not part of the team."""


class DuplicateMember(TeamError):
    """A member with that name already exists."""


class MessageTooLarge(TeamError):
    """A message exceeded the configured byte limit."""


class MailboxFull(TeamError):
    """A member's pending queue reached its configured limit."""


class UnknownTask(TeamError):
    """No task with that id exists on the board."""


class TaskBlocked(TeamError):
    """The task's dependencies are not complete yet."""


class TaskAlreadyClaimed(TeamError):
    """Another member currently owns the task."""


class TaskAlreadyDone(TeamError):
    """The task is complete, so it can no longer be claimed."""


class StaleRevision(TeamError):
    """An update was built on an outdated copy of the task."""


class DependencyCycle(TeamError):
    """A dependency edge would make the task graph cyclic."""


class TaskLimitReached(TeamError):
    """The board already holds the maximum number of active tasks."""


class MemberLimitReached(TeamError):
    """The team already holds the maximum number of members."""


# --------------------------------------------------------------------------
# Memory and evolution
# --------------------------------------------------------------------------
class MemoryError_(AgentEvoError):
    """Base class for memory-related failures."""


class UnknownLesson(MemoryError_):
    """Feedback referred to a lesson id that is not stored."""


# --------------------------------------------------------------------------
# Model layer
# --------------------------------------------------------------------------
class LLMError(AgentEvoError):
    """Base class for model-call failures."""


class ModelUnavailable(LLMError):
    """A model request exhausted its transport retries."""


class MalformedResponse(LLMError):
    """The model replied with something the caller could not parse."""


class MissingAPIKey(LLMError):
    """The real model backend was requested without credentials."""


# --------------------------------------------------------------------------
# Execution sandbox
# --------------------------------------------------------------------------
class SandboxError(AgentEvoError):
    """Base class for command-execution failures."""


class ToolNotPermitted(SandboxError):
    """A tool call was refused by policy rather than failing on its own."""
