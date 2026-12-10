"""core/llm.py로 판정을 부른다. 화면은 15초를 기다리므로 그 전에 끊는다."""
import asyncio
import logging
import time
from typing import Any

from apps.interview.app.ports.output import Judge
from apps.interview.domain.evaluation import JudgeFailed
from core import llm

logger = logging.getLogger(__name__)
SECONDS = 14.0


class CoreJudge(Judge):
    def __init__(self, inner: llm.Llm, seconds: float = SECONDS) -> None:
        self._inner = inner
        self._seconds = seconds

    async def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        started, outcome = time.monotonic(), "ok"
        try:
            async with asyncio.timeout(self._seconds):
                result = await self._inner.generate(llm.Call(system, prompt, schema, "low", 4_000, label="evaluate"))
            return result.data
        except TimeoutError as error:
            outcome = "timeout"
            raise JudgeFailed("AI 응답이 시간 안에 오지 않았습니다.") from error
        except llm.LlmError as error:
            outcome = "failed"
            raise JudgeFailed(str(error)) from error
        finally:  # 답변과 결과는 남기지 않는다
            logger.info("llm feature=evaluate outcome=%s seconds=%.1f", outcome, time.monotonic() - started)
