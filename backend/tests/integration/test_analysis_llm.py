"""LLM 호출 계층과 요청 제한. 실제 LLM과 네트워크 없이 돈다."""
import asyncio
import json
import logging
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from apps.analysis.adapter.outbound.anthropic_llm import AnthropicLlm
from apps.analysis.adapter.outbound.claude_cli_llm import ClaudeCliLlm
from apps.analysis.app.llm_gateway import LlmGateway
from apps.analysis.app.ports.output import LlmClient
from apps.analysis.dependencies import get_job_service
from apps.analysis.domain.errors import LimitExceeded, LlmFailed, RateLimited
from apps.analysis.domain.limits import Limits
from apps.analysis.domain.llm import LlmReply, LlmRequest
from apps.analysis.domain.rate_limit import HOUR, RateLimit
from main import app
from tests.integration.test_analyses import URL, make_service

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
SECRET_CODE = "def very_private_function(): pass"
REQUEST = LlmRequest(feature="explain", system="s", prompt=SECRET_CODE, schema=SCHEMA, effort="low")


class FakeLlm(LlmClient):
    def __init__(self, delay: float = 0, error: Exception | None = None) -> None:
        self.delay, self.error, self.now, self.peak = delay, error, 0, 0

    async def generate(self, request):
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            await asyncio.sleep(self.delay)
            if self.error:
                raise self.error
            return LlmReply({"ok": True}, input_tokens=100, output_tokens=7)
        finally:
            self.now -= 1


def gateway(client, chars=1000, parallel=10, seconds=5.0):
    return LlmGateway(client, chars, parallel, seconds)


def test_usage_is_recorded_without_content(caplog):
    caplog.set_level(logging.INFO)

    async def scenario():
        llm = gateway(FakeLlm())
        await llm.generate(REQUEST)
        await llm.generate(REQUEST)
        return llm.usage["explain"]

    usage = asyncio.run(scenario())
    assert (usage.calls, usage.failures, usage.input_tokens, usage.output_tokens) == (2, 0, 200, 14)
    assert "feature=explain" in caplog.text
    assert "very_private_function" not in caplog.text


@pytest.mark.parametrize("client, seconds", [(FakeLlm(error=LlmFailed("x")), 5.0), (FakeLlm(delay=1), 0.02)])
def test_failures_and_timeouts_are_recorded(client, seconds):
    async def scenario():
        llm = gateway(client, seconds=seconds)
        with pytest.raises(LlmFailed):
            await llm.generate(REQUEST)
        return llm.usage["explain"]

    usage = asyncio.run(scenario())
    assert (usage.calls, usage.failures) == (1, 1)


def test_input_size_and_parallel_limits():
    async def scenario():
        client = FakeLlm(delay=0.02)
        with pytest.raises(LimitExceeded):
            await gateway(client, chars=10).generate(REQUEST)
        assert client.peak == 0
        llm = gateway(client, parallel=2)
        await asyncio.gather(*(llm.generate(REQUEST) for _ in range(6)))
        assert client.peak == 2

    asyncio.run(scenario())


# Anthropic 어댑터


def fake_anthropic(message, seen):
    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get_final_message(self):
            return message

    def stream(**kwargs):
        seen.update(kwargs)
        return Stream()

    return SimpleNamespace(messages=SimpleNamespace(stream=stream))


def message(stop_reason="end_turn", text='{"ok": true}'):
    usage = SimpleNamespace(input_tokens=3, cache_creation_input_tokens=10, cache_read_input_tokens=None, output_tokens=5)
    return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)], usage=usage)


def test_anthropic_adapter_sends_schema_and_no_tools():
    seen: dict = {}
    reply = asyncio.run(AnthropicLlm("", "claude-haiku-5-5", fake_anthropic(message(), seen)).generate(REQUEST))
    assert reply == LlmReply({"ok": True}, input_tokens=13, output_tokens=5)
    assert seen["model"] == "claude-haiku-5-5"
    assert seen["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert "tools" not in seen


@pytest.mark.parametrize("bad", [message("max_tokens"), message("refusal"), message(text="not json")])
def test_anthropic_adapter_rejects_unfinished_results(bad):
    with pytest.raises(LlmFailed):
        asyncio.run(AnthropicLlm("", "m", fake_anthropic(bad, {})).generate(REQUEST))


def test_anthropic_adapter_without_key():
    with pytest.raises(LlmFailed):
        asyncio.run(AnthropicLlm("", "m").generate(REQUEST))


# 헤드리스 어댑터: claude 대신 받은 인자를 돌려주는 작은 프로그램을 부른다


def fake_cli(tmp_path, body: str) -> ClaudeCliLlm:
    script = tmp_path / "fake_claude.py"
    script.write_text(
        "import json, os, sys, time\n"
        "prompt = sys.stdin.buffer.read().decode('utf-8')\n"
        "seen = {'args': sys.argv[1:], 'prompt': prompt, 'files': os.listdir('.')}\n" + body,
        encoding="utf-8",
    )
    return ClaudeCliLlm("claude-haiku-5-5", command=(sys.executable, str(script)))


def test_cli_adapter_disables_tools_and_runs_in_empty_folder(tmp_path):
    llm = fake_cli(
        tmp_path,
        "print(json.dumps({'is_error': False, 'stop_reason': 'tool_use', 'structured_output': seen,"
        " 'usage': {'input_tokens': 2, 'cache_creation_input_tokens': 100, 'output_tokens': 9}}))\n",
    )
    reply = asyncio.run(llm.generate(replace(REQUEST, prompt="한글 코드")))
    args = reply.data["args"]
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert {"-p", "--safe-mode", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"} <= set(args)
    assert json.loads(args[args.index("--json-schema") + 1]) == SCHEMA
    assert reply.data["prompt"] == "한글 코드"
    assert reply.data["files"] == []
    assert (reply.input_tokens, reply.output_tokens) == (102, 9)


@pytest.mark.parametrize(
    "body",
    [
        "print('Not logged in')\n",
        "print(json.dumps({'is_error': True, 'result': 'limit'}))\n",
        "print(json.dumps({'is_error': False, 'stop_reason': 'refusal', 'structured_output': {}}))\n",
        "sys.exit(1)\n",
    ],
)
def test_cli_adapter_failures(tmp_path, body):
    with pytest.raises(LlmFailed):
        asyncio.run(fake_cli(tmp_path, body).generate(REQUEST))


def test_cli_adapter_stops_the_process_on_timeout(tmp_path):
    async def scenario():
        llm = gateway(fake_cli(tmp_path, "time.sleep(30)\n"), seconds=0.5)
        with pytest.raises(LlmFailed):
            await llm.generate(REQUEST)

    asyncio.run(asyncio.wait_for(scenario(), timeout=10))


# 요청 횟수 제한


def test_rate_limit_per_client_total_and_window():
    rate = RateLimit(per_client=2, total=3)
    for client in ("a", "a", "b"):
        rate.check(client, 0)
        rate.record(client, 0)
    with pytest.raises(RateLimited):
        rate.check("a", 1)
    with pytest.raises(RateLimited):
        rate.check("c", 1)
    rate.check("a", HOUR)


def test_too_many_analyses_returns_429(tmp_path):
    service, _ = make_service(tmp_path, limits=replace(Limits(), analyses_per_client_hour=2))
    app.dependency_overrides[get_job_service] = lambda: service
    try:
        with TestClient(app) as client:
            codes = [client.post("/api/analyses", json={"sourceUrl": URL}).status_code for _ in range(3)]
            upload = client.post("/api/analyses/upload", files={"file": ("p.zip", b"x")})
    finally:
        app.dependency_overrides.clear()
    assert codes == [202, 202, 429]
    assert upload.status_code == 429
    assert isinstance(upload.json()["detail"], str)
