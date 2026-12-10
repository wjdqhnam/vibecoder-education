"""모의 면접 답변 판정의 형식과, 코드로 정하는 규칙. 형식은 docs/specs/api.md의 EvaluateResponse."""
import re
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

Verdict = Literal["used", "mentioned", "notUsed"]

MAX_POINTS = 5
MAX_QUESTION_CHARS = 500
MAX_ANSWER_CHARS = 4_000
MAX_SOURCES = 20
MAX_SOURCE_CHARS = 40_000
REQUESTS_PER_WINDOW = 60  # 같은 주소에서 10분 동안
WINDOW_SECONDS = 600.0


class EvaluationError(Exception):
    """메시지는 사용자에게 그대로 보여 주는 문장이다."""


class TooLarge(EvaluationError):
    pass


class RateLimited(EvaluationError):
    pass


class JudgeFailed(EvaluationError):
    pass


@dataclass(frozen=True)
class Point:
    label: str
    why: str


@dataclass(frozen=True)
class Source:
    path: str
    start_line: int
    source: str

    @property
    def end_line(self) -> int:
        return self.start_line + self.source.count("\n")


@dataclass(frozen=True)
class Evidence:
    path: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Result:
    verdict: Verdict
    hit: bool
    quote: str | None
    reason: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Evaluation:
    results: tuple[Result, ...]
    follow_up: str | None


def check_size(question: str, points: Sequence[Point], answer: str, sources: Sequence[Source]) -> None:
    if not points or len(points) > MAX_POINTS or len(sources) > MAX_SOURCES:
        raise TooLarge("판정할 핵심이나 코드의 수가 맞지 않습니다.")
    if len(question) > MAX_QUESTION_CHARS or len(answer) > MAX_ANSWER_CHARS:
        raise TooLarge("답변이 너무 깁니다. 줄여서 다시 시도해 주세요.")
    if sum(len(source.source) for source in sources) > MAX_SOURCE_CHARS:
        raise TooLarge("함께 보낸 코드가 너무 큽니다.")


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def quoted(answer: str, quote: str) -> bool:
    """인용문이 답변에 실제로 있는지. 띄어쓰기와 대소문자 차이는 넘어간다."""
    wanted = _flat(quote)
    return len(wanted) >= 2 and wanted in _flat(answer)


def evaluation(raw: dict[str, Any], points: Sequence[Point], answer: str, sources: Sequence[Source]) -> Evaluation:
    """모델의 판정을 받아 인용문, 근거 줄, 맞힘 여부를 코드로 정한다. 형식이 다르면 ValueError."""
    judged = raw["results"]
    if len(judged) != len(points):
        raise ValueError("판정 수가 핵심 수와 다름")
    results = []
    for item in judged:
        verdict = item["verdict"]
        if verdict not in ("used", "mentioned", "notUsed"):
            raise ValueError("verdict 값이 다름")
        quote = item["quote"].strip()
        found = quoted(answer, quote)
        evidence = []
        for cited in item["evidence"]:
            index = cited["source"]
            if 0 <= index < len(sources):
                source = sources[index]
                if source.start_line <= cited["from"] <= cited["to"] <= source.end_line:
                    evidence.append(Evidence(source.path, cited["from"], cited["to"]))
        results.append(Result(
            verdict=verdict, hit=verdict == "used" and found, quote=quote if found else None,
            reason=item["reason"].strip(), evidence=tuple(evidence),
        ))
    missed = any(not result.hit for result in results)
    return Evaluation(tuple(results), (raw["followUp"].strip() or None) if missed else None)


class RateLimit:
    """LLM 비용이 새지 않게 주소마다 최근 요청 수를 센다."""

    def __init__(self, limit: int = REQUESTS_PER_WINDOW, seconds: float = WINDOW_SECONDS) -> None:
        self._limit, self._seconds = limit, seconds
        self._seen: deque[tuple[float, str]] = deque()

    def take(self, client: str, now: float) -> None:
        while self._seen and now - self._seen[0][0] >= self._seconds:
            self._seen.popleft()
        if sum(1 for _, who in self._seen if who == client) >= self._limit:
            raise RateLimited("요청이 많습니다. 잠시 후 다시 시도해 주세요.")
        self._seen.append((now, client))
