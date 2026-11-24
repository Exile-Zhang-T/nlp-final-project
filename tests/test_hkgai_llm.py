"""HKGAI routing, credential isolation, and compatible response handling."""

import json

import httpx
import pytest

from agentevo import HKGAILLM, Settings
from agentevo.errors import LLMError, MalformedResponse, MissingAPIKey
from agentevo.llm import DEFAULT_HKGAI_BASE_URL, DEFAULT_HKGAI_MODEL, Message
from harness.run_eval import _llm_factory


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    monkeypatch.setattr("agentevo.llm._HKGAI_CONFIG_PATH", tmp_path / "hkgai.local.json")
    for name in ("HKGAI_API_KEY", "HKGAI_BASE_URL", "HKGAI_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_no_fallback_to_deepseek_credentials(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "other-provider-key")
    with pytest.raises(MissingAPIKey, match="HKGAI_API_KEY"):
        HKGAILLM()


def test_environment_and_explicit_overrides(monkeypatch):
    monkeypatch.setenv("HKGAI_API_KEY", " env-key ")
    monkeypatch.setenv("HKGAI_BASE_URL", "https://course.example/v1")
    monkeypatch.setenv("HKGAI_MODEL", "course-model")
    llm = HKGAILLM()
    assert (llm.api_key, llm.model, llm.base_url) == (
        "env-key", "course-model", "https://course.example/v1"
    )
    explicit = HKGAILLM(api_key="explicit", model="other", base_url="https://other.example/api")
    assert (explicit.api_key, explicit.model, explicit.base_url) == (
        "explicit", "other", "https://other.example/api"
    )


def test_gateway_timeout_is_configurable_and_defaults_to_300(monkeypatch):
    monkeypatch.setenv("HKGAI_API_KEY", "test-key")
    monkeypatch.delenv("HKGAI_TIMEOUT_SECONDS", raising=False)
    assert HKGAILLM().timeout == 300.0
    monkeypatch.setenv("HKGAI_TIMEOUT_SECONDS", "240")
    assert HKGAILLM().timeout == 240.0


def test_default_gateway_request_and_token_accounting(monkeypatch):
    def post(url, *, headers, json, timeout):
        assert url == DEFAULT_HKGAI_BASE_URL + "/chat/completions"
        assert headers["Authorization"] == "Bearer test-key"
        assert json == {
            "model": DEFAULT_HKGAI_MODEL,
            "messages": [{"role": "user", "content": "hello"}],
            "temperature": 0.0,
            "stream": False,
        }
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": '{"final":"ok"}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    monkeypatch.setattr(httpx, "post", post)
    llm = HKGAILLM(api_key="test-key")
    assert llm.complete([Message("user", "hello")]) == '{"final":"ok"}'
    assert llm.usage.total_tokens == 15
    assert llm.usage.calls == 1
    assert llm.name == f"hkgai:{DEFAULT_HKGAI_MODEL}"


@pytest.mark.parametrize("content", [None, "", "  ", [], {}])
def test_invalid_content_is_not_a_success(monkeypatch, content):
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Response(
        200, request=httpx.Request("POST", url),
        json={"choices": [{"message": {"content": content}}]},
    ))
    with pytest.raises(MalformedResponse, match="hkgai"):
        HKGAILLM(api_key="test-key").complete([])


def test_request_failure_is_bounded_and_names_provider(monkeypatch):
    attempts = []

    def post(url, **kw):
        attempts.append(url)
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(LLMError, match="hkgai"):
        HKGAILLM(api_key="test-key", max_retries=1).complete([])
    assert len(attempts) == 2


def test_secrets_hidden_in_repr_and_diagnostics():
    settings = Settings.from_env({"HKGAI_API_KEY": "private-test-value"})
    assert settings.describe()["hkgai_api_key"] == "set"
    assert settings.hkgai_base_url == DEFAULT_HKGAI_BASE_URL
    assert settings.hkgai_model == DEFAULT_HKGAI_MODEL
    assert "private-test-value" not in repr(settings) + json.dumps(settings.describe())
    assert "private-test-value" not in repr(HKGAILLM(api_key="private-test-value"))


def test_harness_factory_uses_hkgai_defaults_and_separate_clients(monkeypatch):
    monkeypatch.setenv("HKGAI_API_KEY", "test-key")
    factory = _llm_factory("hkgai")
    first, second = factory("researcher"), factory("engineer")
    assert isinstance(first, HKGAILLM)
    assert first.model == DEFAULT_HKGAI_MODEL
    assert first is not second and first.usage is not second.usage
    assert _llm_factory("hkgai", "override")("writer").model == "override"


def test_factory_keeps_deepseek_default(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    model = _llm_factory("deepseek")("engineer")
    assert model.name == "deepseek:deepseek-flash"
    assert model.thinking_enabled is False


def test_local_key_used_by_client_and_diagnostics(monkeypatch, tmp_path):
    path = tmp_path / "hkgai.local.json"
    path.write_text(json.dumps({"api_key": "local-test-key"}), encoding="utf-8")
    assert HKGAILLM().api_key == "local-test-key"
    assert Settings.from_env({}).hkgai_api_key == "local-test-key"
    assert "local-test-key" not in repr(HKGAILLM())
    monkeypatch.setenv("HKGAI_API_KEY", "env-override")
    assert HKGAILLM().api_key == "env-override"
    assert HKGAILLM(api_key="explicit-override").api_key == "explicit-override"


@pytest.mark.parametrize("raw", ['{broken secret', '[]', '{"api_key": 12}'])
def test_invalid_local_config_has_safe_error(tmp_path, raw):
    (tmp_path / "hkgai.local.json").write_text(raw, encoding="utf-8")
    with pytest.raises(MissingAPIKey, match="api_key string") as caught:
        HKGAILLM()
    assert raw not in str(caught.value)
