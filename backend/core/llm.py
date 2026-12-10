"""LLM 호출. 도구를 주지 않고 JSON 스키마로 결과를 받는다. 각 BC는 outbound 어댑터에서 이 파일을 쓴다.

배포는 Anthropic API(`LLM_PROVIDER=anthropic`), 개발은 이 컴퓨터에 로그인된 Claude Code 헤드리스
(`claude -p`, `LLM_PROVIDER=claude-cli`)를 쓴다.

헤드리스는 분석 대상이 믿을 수 없는 입력이므로 도구, MCP, 설정, 훅, 스킬을 모두 끄고 빈 폴더에서 실행한다.
그래도 Claude Code는 계정 이메일과 실행 환경 정보를 프롬프트에 붙이며(2.1.337에서 확인) 끌 수 없다.
남의 저장소를 분석하면 결과에 섞일 수 있으므로 본인 개발에만 쓴다.

로그에는 내용을 남기지 않는다.
"""
import asyncio
import json
import logging
import shutil
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import anthropic

from core import metrics
from core.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-haiku-5-5"
_FAILED = "AI 호출에 실패했습니다. 잠시 후 다시 시도해 주세요."
_CLI_FAILED = "AI 호출에 실패했습니다. Claude Code 로그인 상태를 확인해 주세요."
_ISOLATION = (
    "--safe-mode", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
    "--disable-slash-commands", "--no-session-persistence",
)


class LlmError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 문장을 담는다. code는 사용 지표에 남기는 실패 종류다."""

    def __init__(self, message: str, code: str = "failed") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Call:
    system: str
    prompt: str
    schema: dict[str, Any]  # 결과의 JSON 스키마
    effort: str  # low, medium, high
    max_tokens: int = 16_000
    label: str = ""  # 사용 지표에서 기능을 나누는 이름. 예: trace, ask
    retry: bool = False  # 결과를 못 써서 다시 부른 호출


@dataclass(frozen=True)
class Result:
    data: dict[str, Any]
    input_tokens: int
    output_tokens: int


class Llm(ABC):
    @abstractmethod
    async def generate(self, call: Call) -> Result:
        """스키마에 맞는 결과를 돌려준다. 실패하면 LlmError."""


class AnthropicLlm(Llm):
    def __init__(self, api_key: str, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        self._api_key = api_key
        self._model = model
        self._client = client

    async def generate(self, call: Call) -> Result:
        if self._client is None:
            if not self._api_key:
                raise LlmError("AI 설정이 없어 분석할 수 없습니다.")
            self._client = anthropic.AsyncAnthropic(api_key=self._api_key)
        try:
            async with self._client.messages.stream(
                model=self._model,
                max_tokens=call.max_tokens,
                system=call.system,
                messages=[{"role": "user", "content": call.prompt}],
                output_config={
                    "effort": call.effort,
                    "format": {"type": "json_schema", "schema": call.schema},
                },
            ) as stream:
                message = await stream.get_final_message()
        except anthropic.AnthropicError as error:
            raise LlmError(_FAILED) from error

        if message.stop_reason != "end_turn":  # refusal, max_tokens 등은 결과를 쓰지 않는다
            raise LlmError(f"AI가 결과를 끝까지 만들지 못했습니다. ({message.stop_reason})", str(message.stop_reason))
        try:
            data = json.loads(next(block.text for block in message.content if block.type == "text"))
        except (StopIteration, ValueError) as error:
            raise LlmError(_FAILED) from error
        usage = message.usage
        read = usage.input_tokens + (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
        return Result(data=data, input_tokens=read, output_tokens=usage.output_tokens)


class ClaudeCliLlm(Llm):
    def __init__(self, model: str, command: tuple[str, ...] = ()) -> None:
        self._model = model
        self._command = command

    async def generate(self, call: Call) -> Result:
        command = self._command
        if not command:
            found = shutil.which("claude")
            if not found:
                raise LlmError("claude 명령을 찾을 수 없습니다.")
            command = (found,)
        arguments = [
            *command, "-p",
            "--model", self._model,
            "--effort", call.effort,
            "--output-format", "json",
            "--system-prompt", call.system,
            "--json-schema", json.dumps(call.schema, ensure_ascii=False),
            *_ISOLATION,
        ]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
            # 서버의 이벤트 루프 종류에 상관없이 돌도록 스레드에서 기다린다
            process = subprocess.Popen(
                arguments, cwd=empty, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            running = asyncio.ensure_future(asyncio.to_thread(process.communicate, call.prompt.encode("utf-8")))
            try:
                output, _ = await asyncio.shield(running)
            except asyncio.CancelledError:
                process.kill()
                await asyncio.wait([running])
                raise
        return self._result(process.returncode, output)

    def _result(self, returncode: int, output: bytes) -> Result:
        try:
            body = json.loads(output.decode("utf-8"))
            data = body.get("structured_output")
            usage = body.get("usage") or {}
        except (ValueError, AttributeError) as error:
            raise LlmError(_CLI_FAILED) from error
        if body.get("stop_reason") == "refusal":
            raise LlmError("AI가 결과를 끝까지 만들지 못했습니다. (refusal)", "refusal")
        if returncode != 0 or body.get("is_error") or not isinstance(data, dict):
            raise LlmError(_CLI_FAILED)
        if (body.get("num_turns") or 0) > 2:  # 보통은 2번. 더 많으면 안에서 다시 물은 것이고 입력 토큰이 겹쳐 세어진다
            logger.info("llm turns=%s", body.get("num_turns"))
        read = sum(usage.get(key) or 0 for key in
                   ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        return Result(data=data, input_tokens=read, output_tokens=usage.get("output_tokens") or 0)


class Measured(Llm):
    """호출마다 토큰과 걸린 시간을 사용 지표에 남긴다. 프롬프트와 결과는 남기지 않는다."""

    def __init__(self, inner: Llm) -> None:
        self._inner = inner

    async def generate(self, call: Call) -> Result:
        cap = _number(metrics.setting("daily_cost_limit"))
        if cap > 0 and metrics.cost_today() >= cap:  # 관리자가 정한 하루 비용 상한
            metrics.record("limit", reason="DailyCost")
            raise LlmError("오늘 AI 사용 한도에 도달했습니다. 내일 다시 시도해 주세요.", "cost_limit")
        started = time.monotonic()
        common = {"label": call.label or "other", "effort": call.effort, "retry": call.retry}
        try:
            result = await self._inner.generate(call)
        except LlmError as error:
            metrics.record("llm", ok=False, status=error.code, ms=int((time.monotonic() - started) * 1000), **common)
            raise
        except asyncio.CancelledError:  # 부른 쪽의 시간 제한에 걸려 끊긴 호출
            metrics.record("llm", ok=False, status="timeout", ms=int((time.monotonic() - started) * 1000), **common)
            raise
        metrics.record(
            "llm", ok=True, status="ok", ms=int((time.monotonic() - started) * 1000),
            input=result.input_tokens, output=result.output_tokens, **common,
        )
        return result


def _number(text: str | None) -> float:
    try:
        return float(text or 0)
    except ValueError:
        return 0.0


def build_llm() -> Llm:
    settings = get_settings()
    model = settings.llm_model or DEFAULT_MODEL
    if settings.llm_provider == "claude-cli":  # 개발용 헤드리스 모드
        return Measured(ClaudeCliLlm(model))
    if settings.llm_provider == "anthropic":
        return Measured(AnthropicLlm(settings.llm_api_key, model))
    raise ValueError("LLM_PROVIDER는 anthropic 또는 claude-cli여야 합니다.")
