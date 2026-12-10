from abc import ABC, abstractmethod
from typing import Any


class Answerer(ABC):
    @abstractmethod
    async def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        """스키마에 맞는 결과를 돌려준다. 실패하면 AnswerFailed."""
