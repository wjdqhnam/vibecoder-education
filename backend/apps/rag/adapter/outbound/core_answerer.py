"""core/llm.py로 답변을 받는다. 화면은 15초를 기다리므로 그 전에 끊는다."""
import asyncio
import logging
import time
from typing import Any

from apps.rag.app.ports.output import Answerer
from apps.rag.domain.answer import AnswerFailed
from core import llm

logger = logging.getLogger(__name__)
SECONDS = 14.0


class CoreAnswerer(Answerer):
    def __init__(self, inner: llm.Llm, seconds: float = SECONDS) -> None:
        self._inner = inner
        self._seconds = seconds

    async def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        started, outcome = time.monotonic(), "ok"
        try:
            async with asyncio.timeout(self._seconds):
                result = await self._inner.generate(llm.Call(system, prompt, schema, "low", 4_000, label="ask"))
            return result.data
        except TimeoutError as error:
            outcome = "timeout"
            raise AnswerFailed("AI 응답이 시간 안에 오지 않았습니다.") from error
        except llm.LlmError as error:
            outcome = "failed"
            raise AnswerFailed(str(error)) from error
        finally:  # 질문과 답변은 남기지 않는다
            logger.info("llm feature=ask outcome=%s seconds=%.1f", outcome, time.monotonic() - started)
