"""모든 LLM 호출이 지나는 곳. 크기·동시 호출·시간을 제한하고 사용량을 기록한다.

로그에는 기능 이름, 토큰 수, 시간, 오류 종류만 남긴다. 프롬프트와 결과는 남기지 않는다.
"""
import asyncio
import logging
import time

from apps.analysis.app.ports.output import LlmClient
from apps.analysis.domain.errors import LimitExceeded, LlmFailed
from apps.analysis.domain.llm import LlmReply, LlmRequest, Usage

logger = logging.getLogger(__name__)


class LlmGateway:
    def __init__(self, client: LlmClient, max_input_chars: int, parallel: int, seconds: float) -> None:
        self._client = client
        self._max_input_chars = max_input_chars
        self._slots = asyncio.Semaphore(parallel)
        self._seconds = seconds
        self.usage: dict[str, Usage] = {}  # 기능 이름 -> 누적 사용량

    async def generate(self, request: LlmRequest) -> LlmReply:
        if len(request.system) + len(request.prompt) > self._max_input_chars:
            raise LimitExceeded("분석에 보낼 내용이 너무 큽니다.")
        usage = self.usage.setdefault(request.feature, Usage())
        async with self._slots:
            started = time.monotonic()
            reply, outcome = None, "ok"
            try:
                async with asyncio.timeout(self._seconds):
                    reply = await self._client.generate(request)
                return reply
            except TimeoutError as error:
                outcome = "timeout"
                raise LlmFailed("AI 응답이 시간 안에 오지 않았습니다. 다시 시도해 주세요.") from error
            except BaseException as error:
                outcome = type(error).__name__
                raise
            finally:
                seconds = time.monotonic() - started
                usage.calls += 1
                usage.seconds += seconds
                usage.failures += reply is None
                usage.input_tokens += reply.input_tokens if reply else 0
                usage.output_tokens += reply.output_tokens if reply else 0
                logger.info(
                    "llm feature=%s outcome=%s seconds=%.1f input=%d output=%d",
                    request.feature, outcome, seconds,
                    reply.input_tokens if reply else 0, reply.output_tokens if reply else 0,
                )
