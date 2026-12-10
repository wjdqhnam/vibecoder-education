"""LLM 호출의 요청과 응답. 제공사와 무관한 형식이다."""
from dataclasses import dataclass
from typing import Any, Literal

Effort = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class LlmRequest:
    feature: str  # 사용량을 나눠 기록하는 이름. 예: map-plan, explain
    system: str
    prompt: str
    schema: dict[str, Any]  # 결과의 JSON 스키마
    effort: Effort
    max_tokens: int = 16_000
    retry: bool = False  # 결과를 못 써서 다시 부른 호출


@dataclass(frozen=True)
class LlmReply:
    data: dict[str, Any]
    input_tokens: int
    output_tokens: int


@dataclass
class Usage:
    calls: int = 0
    failures: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
