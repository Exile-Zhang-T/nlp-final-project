"""Model backends.

Model backends share one interface:

* :class:`ScriptedLLM` / :class:`RuleLLM` -- deterministic, offline, free. All
  tests and the default demo use these, so results are reproducible without an
  API key.
* :class:`DeepSeekLLM` -- the real backend. Assignment constraint 2.6 forbids
  OpenAI/Anthropic APIs, so this talks to DeepSeek over plain HTTP rather than
  going through the OpenAI SDK.
* :class:`HKGAILLM` -- the course HKGAI gateway, using its own credentials.
* :class:`LocalLLM` -- a compatible local model server.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Protocol

from .errors import LLMError, MalformedResponse, MissingAPIKey

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
#: V4.1 Flash is the canonical model for both Lead and workers.
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
DEFAULT_DEEPSEEK_LEAD_MODEL = "deepseek-flash"
DEFAULT_DEEPSEEK_LEAD_REASONING_EFFORT = "max"
DEFAULT_HKGAI_BASE_URL = "https://api1.hkgai.net/v1"
DEFAULT_HKGAI_MODEL = "t2_hkgai-v3_fp8_1m_e7"


_HKGAI_CONFIG_PATH = Path(__file__).resolve().parents[2] / "hkgai.local.json"
_DEEPSEEK_CONFIG_PATH = Path(__file__).resolve().parents[2] / "deepseek.local.json"


def deepseek_model_for_role(role: str | None) -> str:
    """Return the canonical model for a team role."""
    worker = (
        os.environ.get("DEEPSEEK_MODEL", "").strip()
        or DEFAULT_DEEPSEEK_MODEL
    )
    if role != "lead":
        return worker
    return (
        os.environ.get("DEEPSEEK_LEAD_MODEL", "").strip()
        or DEFAULT_DEEPSEEK_LEAD_MODEL
    )


def deepseek_role_options(role: str | None) -> dict[str, object]:
    """Model and thinking policy used by the workbench and experiment harness."""
    is_lead = role == "lead"
    return {
        "model": deepseek_model_for_role(role),
        "thinking_enabled": is_lead,
        "reasoning_effort": (
            DEFAULT_DEEPSEEK_LEAD_REASONING_EFFORT if is_lead else ""
        ),
    }


def deepseek_llm_for_role(
    role: str | None,
    *,
    model: str = "",
) -> "DeepSeekLLM":
    """Build a DeepSeek backend with the default per-role thinking policy."""
    options = deepseek_role_options(role)
    if model.strip():
        options["model"] = model.strip()
    return DeepSeekLLM(**options)


def resolve_hkgai_api_key(env: Mapping[str, str] | None = None) -> str:
    """Environment override, then the checkout's untracked local credential."""
    env = os.environ if env is None else env
    key = env.get("HKGAI_API_KEY", "").strip()
    if key:
        return key
    try:
        raw = _HKGAI_CONFIG_PATH.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""
    except OSError:
        raise MissingAPIKey("Cannot read hkgai.local.json") from None
    try:
        data = json.loads(raw)
        key = data["api_key"]
        if not isinstance(key, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise MissingAPIKey("hkgai.local.json must contain an api_key string") from None
    return key.strip()


def resolve_deepseek_api_key(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    key = env.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    try:
        raw = _DEEPSEEK_CONFIG_PATH.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""
    except OSError:
        raise MissingAPIKey("Cannot read deepseek.local.json") from None
    try:
        data = json.loads(raw)
        key = data["api_key"]
        if not isinstance(key, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise MissingAPIKey(
            "deepseek.local.json must contain an api_key string"
        ) from None
    return key.strip()


@dataclass(frozen=True)
class Message:
    """One turn handed to the model."""

    role: str
    content: str
    reasoning_content: str = ""


@dataclass
class Usage:
    """Token accounting, so the harness can report cost."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    reasoning_tokens: int = 0
    calls: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


def record_usage(target: Usage, usage: Mapping[str, object] | None) -> None:
    """Apply Chat Completions or Responses-style token accounting."""
    usage = usage or {}

    def number(name: str) -> int:
        value = usage.get(name, 0)
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    prompt = number("prompt_tokens") or number("input_tokens")
    completion = number("completion_tokens") or number("output_tokens")
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        details = usage.get("input_tokens_details")
    if not isinstance(details, dict):
        details = {}
    hit = number("prompt_cache_hit_tokens") or int(
        details.get("cached_tokens", 0) or 0
    )
    miss = number("prompt_cache_miss_tokens")
    if not miss and prompt:
        miss = max(0, prompt - hit)
    completion_details = usage.get("completion_tokens_details")
    if not isinstance(completion_details, dict):
        completion_details = usage.get("output_tokens_details")
    if not isinstance(completion_details, dict):
        completion_details = {}
    reasoning = int(completion_details.get("reasoning_tokens", 0) or 0)
    target.prompt_tokens += prompt
    target.completion_tokens += completion
    target.cache_hit_tokens += hit
    target.cache_miss_tokens += miss
    target.reasoning_tokens += reasoning
    target.calls += 1


class LLM(Protocol):
    """The single method every backend must provide."""

    def complete(self, messages: list[Message]) -> str:  # pragma: no cover
        ...


# ---------------------------------------------------------------------------
# Deterministic backends
# ---------------------------------------------------------------------------
class ScriptedLLM:
    """Returns pre-written replies in order.

    Used by unit tests that need to pin down exact model output, including
    malformed output.
    """

    def __init__(self, replies: list[str], *, name: str = "scripted") -> None:
        self.name = name
        self._replies = list(replies)
        self.calls: list[list[Message]] = []

    @property
    def remaining(self) -> int:
        return len(self._replies)

    def complete(self, messages: list[Message]) -> str:
        self.calls.append(list(messages))
        if not self._replies:
            raise LLMError(
                f"{self.name}: script exhausted after {len(self.calls)} call(s)"
            )
        return self._replies.pop(0)


class RolePrefixedLLM:
    """Apply one role instruction to every model call through a backend."""

    def __init__(self, inner, prompt: str):
        self.inner = inner
        self.prompt = prompt.strip()

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def _with_role(self, messages: list[Message]) -> list[Message]:
        if messages and messages[0].role == "system":
            return [
                Message(
                    "system",
                    f"{self.prompt}\n\n{messages[0].content}",
                    messages[0].reasoning_content,
                ),
                *messages[1:],
            ]
        return [Message("system", self.prompt), *messages]

    def complete(self, messages):
        return self.inner.complete(self._with_role(messages))

    def complete_structured(self, messages, schema):
        if not hasattr(self.inner, "complete_structured"):
            return self.complete(messages)
        return self.inner.complete_structured(self._with_role(messages), schema)

    def complete_action(self, messages, registry):
        if not hasattr(self.inner, "complete_action"):
            return self.complete(messages)
        return self.inner.complete_action(self._with_role(messages), registry)


class RuleLLM:
    """Derives a reply from the conversation via a caller-supplied function.

    The demo uses this to emulate a competent-but-simple teammate without any
    network access.
    """

    def __init__(
        self,
        responder: Callable[[list[Message]], str],
        *,
        name: str = "rule",
    ) -> None:
        self.name = name
        self._responder = responder
        self.calls: list[list[Message]] = []

    def complete(self, messages: list[Message]) -> str:
        self.calls.append(list(messages))
        return self._responder(list(messages))


# ---------------------------------------------------------------------------
# Real backend
# ---------------------------------------------------------------------------
@dataclass
class DeepSeekLLM:
    """Thin wrapper over DeepSeek's chat-completions endpoint."""

    api_key: str = field(default="", repr=False)
    model: str = ""
    base_url: str = ""
    temperature: float = 0.0
    thinking_enabled: bool = False
    reasoning_effort: str = ""
    timeout: float = 0.0
    max_retries: int = 2
    usage: Usage = field(default_factory=Usage)
    last_reasoning_content: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        self.model = (
            self.model.strip()
            or os.environ.get("DEEPSEEK_MODEL", "").strip()
            or DEFAULT_DEEPSEEK_MODEL
        )
        self.base_url = (
            self.base_url.strip()
            or os.environ.get("DEEPSEEK_BASE_URL", "").strip()
            or DEFAULT_DEEPSEEK_BASE_URL
        )
        self.reasoning_effort = self.reasoning_effort.strip().lower()
        if self.thinking_enabled and not self.reasoning_effort:
            self.reasoning_effort = DEFAULT_DEEPSEEK_LEAD_REASONING_EFFORT
        if not self.thinking_enabled:
            self.reasoning_effort = ""
        if self.timeout <= 0:
            raw_timeout = os.environ.get(
                "DEEPSEEK_TIMEOUT_SECONDS", "180"
            ).strip()
            try:
                self.timeout = float(raw_timeout)
            except ValueError:
                self.timeout = 180.0
            if self.timeout <= 0:
                self.timeout = 180.0
        if not self.api_key:
            self.api_key = resolve_deepseek_api_key()
        if not self.api_key:
            raise MissingAPIKey(
                "DeepSeekLLM needs an API key: pass api_key=, set "
                "DEEPSEEK_API_KEY, or create deepseek.local.json"
            )

    @property
    def name(self) -> str:
        return f"deepseek:{self.model}"

    def completion_options(self) -> dict[str, object]:
        """Provider options that differ between thinking and tool modes."""
        if self.thinking_enabled:
            options: dict[str, object] = {
                "thinking": {"type": "enabled"},
            }
            if self.reasoning_effort:
                options["reasoning_effort"] = self.reasoning_effort
            return options
        return {
            "temperature": self.temperature,
            "thinking": {"type": "disabled"},
        }

    def complete(self, messages: list[Message]) -> str:
        import httpx  # imported lazily so offline use needs no network stack

        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            **self.completion_options(),
        }
        if not self.native_tools and self.supports_json_object_mode:
            payload["response_format"] = {"type": "json_object"}
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        self.last_reasoning_content = ""
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(
                    url, headers=headers, json=payload, timeout=self.timeout
                )
                response.raise_for_status()
                body = response.json()
                record_usage(self.usage, body.get("usage"))
                try:
                    choice = body["choices"][0]
                    if choice.get("finish_reason") == "length":
                        raise MalformedResponse(
                            f"{self.name} response was truncated at the completion limit"
                        )
                    message = choice["message"]
                    content = message["content"]
                except (KeyError, IndexError, TypeError) as exc:
                    raise MalformedResponse(
                        f"unexpected {self.name} payload shape"
                    ) from exc
                if not isinstance(content, str) or not content.strip():
                    raise MalformedResponse(f"{self.name} returned no text content")
                reasoning = message.get("reasoning_content")
                self.last_reasoning_content = (
                    reasoning if isinstance(reasoning, str) else ""
                )
                return content
            except MalformedResponse:
                raise
            except Exception as exc:  # network / HTTP errors
                last_error = exc
                if attempt >= self.max_retries:
                    break
        raise LLMError(f"{self.name} call failed after retries: {last_error}")

    native_tools = True
    supports_json_object_mode = True

    def complete_action(self, messages, registry):
        from .native import action

        return action(self, messages, registry) if self.native_tools else self.complete(messages)

    def complete_structured(self, messages, schema):
        from .native import structured_object

        return structured_object(self, messages, schema)


@dataclass
class HKGAILLM(DeepSeekLLM):
    """Course gateway using the shared chat-completions transport.

    Explicit constructor values override HKGAI_* environment settings.
    base_url includes the API prefix (normally /v1), not /chat/completions.
    No DeepSeek credential or endpoint is used as a fallback.
    """

    model: str = ""
    base_url: str = ""

    def __post_init__(self) -> None:
        self.api_key = self.api_key.strip() or resolve_hkgai_api_key()
        self.model = (
            self.model.strip()
            or os.environ.get("HKGAI_MODEL", "").strip()
            or DEFAULT_HKGAI_MODEL
        )
        self.base_url = (
            self.base_url.strip()
            or os.environ.get("HKGAI_BASE_URL", "").strip()
            or DEFAULT_HKGAI_BASE_URL
        )
        if not self.api_key:
            raise MissingAPIKey(
                "HKGAILLM needs an API key: pass api_key= or set HKGAI_API_KEY"
            )
        # The course gateway can take longer to return source-code analysis.
        # Keep this configurable while using a safer default than the generic
        # 60-second timeout inherited from DeepSeekLLM.
        timeout_value = os.environ.get("HKGAI_TIMEOUT_SECONDS", "300").strip()
        try:
            configured_timeout = float(timeout_value)
        except (TypeError, ValueError):
            configured_timeout = 300.0
        if configured_timeout > 0:
            self.timeout = configured_timeout

    native_tools: bool = True
    supports_json_object_mode = False

    def complete_action(self, messages, registry):
        from .native import action
        return action(self, messages, registry) if self.native_tools else self.complete(messages)

    def completion_options(self) -> dict[str, object]:
        return {"temperature": self.temperature}

    def complete_structured(self, messages, schema):
        from .native import structured
        return structured(self, messages, schema)

    @property
    def name(self) -> str:
        return f"hkgai:{self.model}"


DEFAULT_LOCAL_BASE_URL = "http://127.0.0.1:1234/v1"


@dataclass
class LocalLLM:
    """Any OpenAI-compatible local server: LM Studio, Ollama, llama.cpp, vLLM.

    Same wire format as the hosted backend, no SDK, no key. Two reasons this
    matters beyond "free":

    * **A weaker model is a better instrument.** The hosted model passes every
      task in the dev set, so nothing can be measured except cost. A 27B local
      model is likely to fail some of them, which is exactly the headroom the
      experiments have been missing.
    * **No per-run bill** means the repeats that the last three corrections
      demanded become affordable.

    ``max_tokens`` is deliberately generous: Qwen3-class models emit a block of
    reasoning tokens before the answer, and a tight cap truncates the answer
    away (measured: 40 tokens produced 35 reasoning tokens and a half sentence).
    """

    model: str
    base_url: str = DEFAULT_LOCAL_BASE_URL
    temperature: float = 0.0
    timeout: float = 300.0
    max_retries: int = 2
    max_tokens: int = 2048
    usage: Usage = field(default_factory=Usage)

    @property
    def name(self) -> str:
        return f"local:{self.model}"

    def __post_init__(self) -> None:
        # A thinking model's budget is a per-deployment property, not a
        # constant: the MoE variant here spends 2-4k tokens reasoning before it
        # emits anything, and an 8B model needs far less. Reading it from the
        # environment keeps that decision with whoever runs the model.
        override = os.environ.get("AGENTEVO_LOCAL_MAX_TOKENS", "").strip()
        if override:
            try:
                value = int(override)
            except ValueError:
                value = 0
            if value > 0:
                self.max_tokens = value

    def complete(self, messages: list[Message]) -> str:
        import httpx  # lazy: offline unit tests need no network stack

        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        url = f"{self.base_url.rstrip('/')}/chat/completions"

        last_error: Exception | None = None
        escalated = False
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(url, json=payload, timeout=self.timeout)
                response.raise_for_status()
                body = response.json()
                self.usage.calls += 1
                usage = body.get("usage") or {}
                self.usage.prompt_tokens += int(usage.get("prompt_tokens", 0))
                self.usage.completion_tokens += int(usage.get("completion_tokens", 0))
                try:
                    content = body["choices"][0]["message"].get("content")
                except (KeyError, IndexError, TypeError) as exc:
                    raise MalformedResponse(
                        f"unexpected local payload shape: {body!r}"
                    ) from exc
                if content is None:
                    # A thinking model can spend the whole budget on reasoning
                    # and return no content. That is a model failure, not an
                    # empty answer, and it must not be parsed as ``{}``.
                    raise MalformedResponse(
                        "local model returned no content (budget spent on reasoning?)"
                    )
                if not content.strip():
                    # Same failure, different shape: an empty string rather than
                    # null. Measured with a Qwen3 MoE model -- 2048 tokens of
                    # budget went entirely into reasoning and the reply was ''.
                    # Doubling the budget once is the cheap fix; raising
                    # immediately would waste the whole task.
                    if not escalated:
                        escalated = True
                        self.max_tokens = min(self.max_tokens * 2, 8192)
                        payload["max_tokens"] = self.max_tokens
                        continue
                    raise MalformedResponse(
                        "local model returned an empty reply after doubling the "
                        "token budget (reasoning consumed it)"
                    )
                return content
            except MalformedResponse:
                raise
            except Exception as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
        raise LLMError(f"local model call failed after retries: {last_error}")


# ---------------------------------------------------------------------------
# Action protocol
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Action:
    """A parsed model decision.

    Exactly one of ``tool`` / ``final`` is set:

    * ``tool`` -- call ``tools[tool]`` with ``args``, then continue the loop.
    * ``final`` -- the agent is done; ``text`` is its answer.

    ``thought`` is kept for the trajectory record (the report uses it to explain
    failure modes).
    """

    thought: str = ""
    tool: str | None = None
    args: dict = field(default_factory=dict)
    final: str | None = None

    @property
    def is_final(self) -> bool:
        return self.final is not None


_ACTION_EXAMPLE = (
    '{"thought": "why", "tool": "write_file", "args": {"path": "out.md", "content": "..."}}'
    " or "
    '{"thought": "why", "final": "the answer"}'
)


def parse_action(text: str) -> Action:
    """Parse one model reply into an :class:`Action`.

    The model is asked to answer with a single JSON object. We tolerate fenced
    code blocks and surrounding prose because real models add both; anything
    else raises :class:`MalformedResponse` so the agent loop can retry.
    """
    if text is None:
        raise MalformedResponse("model returned None")

    payload = text.strip()
    if not payload:
        raise MalformedResponse("model returned an empty reply")

    # Strip a ```json ... ``` fence if present.
    if payload.startswith("```"):
        lines = payload.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        payload = "\n".join(lines).strip()

    # Fall back to the outermost {...} span when the model wraps JSON in prose.
    if not payload.startswith("{"):
        start = payload.find("{")
        end = payload.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise MalformedResponse(
                f"no JSON object found in reply: {text[:200]!r}"
            )
        payload = payload[start : end + 1]

    try:
        from .protocol import loads, ACTION
        data = loads(payload, ACTION)
    except json.JSONDecodeError as exc:
        raise MalformedResponse(f"reply is not valid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise MalformedResponse(f"reply must be a JSON object, got {type(data).__name__}")

    thought = str(data.get("thought", ""))

    if "final" in data and data["final"] is not None:
        return Action(thought=thought, final=str(data["final"]))

    tool = data.get("tool")
    if not tool or not isinstance(tool, str):
        raise MalformedResponse(
            f"reply needs either 'tool' or 'final'. Expected something like {_ACTION_EXAMPLE}"
        )

    args = data.get("args") or {}
    if not isinstance(args, dict):
        raise MalformedResponse("'args' must be a JSON object")

    return Action(thought=thought, tool=tool, args=args)
