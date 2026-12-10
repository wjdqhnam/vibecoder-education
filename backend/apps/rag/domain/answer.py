"""질문 도우미 답변의 형식과, 코드로 정하는 규칙. 형식은 docs/specs/api.md의 AskResponse."""
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

Status = Literal["matched", "answered", "guess", "noEvidence"]

MAX_QUESTION_CHARS = 500
MAX_SOURCES = 20
MAX_SOURCE_CHARS = 40_000
MAX_STEPS = 4
REQUESTS_PER_WINDOW = 60  # 같은 주소에서 10분 동안
WINDOW_SECONDS = 600.0


class AskError(Exception):
    """메시지는 사용자에게 그대로 보여 주는 문장이다."""


class TooLarge(AskError):
    pass


class RateLimited(AskError):
    pass


class AnswerFailed(AskError):
    pass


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
class Step:
    say: str
    path: tuple[str, ...]  # 이 설명을 할 때 열어야 하는 화면
    lines: tuple[int, int] | None = None  # 지금 보는 코드(sources의 첫 번째)에서 강조할 줄
    evidence: tuple[Evidence, ...] | None = None


@dataclass(frozen=True)
class Answer:
    title: str
    steps: tuple[Step, ...]
    your_turn: str | None = None


@dataclass(frozen=True)
class Reply:
    status: Status
    answer: Answer | None = None
    matched_question_id: str | None = None
    topic: str = "other"  # 사용 지표용 질문 주제. 응답에는 넣지 않는다


TOPICS = ("concept", "location", "flow", "interview", "other")


def check_size(question: str, sources: Sequence[Source]) -> None:
    if not question.strip() or len(question) > MAX_QUESTION_CHARS:
        raise TooLarge("질문은 500자 안으로 적어 주세요.")
    if len(sources) > MAX_SOURCES or sum(len(source.source) for source in sources) > MAX_SOURCE_CHARS:
        raise TooLarge("함께 보낸 코드가 너무 큽니다.")


def reply(raw: dict[str, Any], path: Sequence[str], sources: Sequence[Source], allow_guess: bool) -> Reply:
    """근거 줄이 보낸 코드 안에 있는 설명만 답변으로 쓴다. 하나도 없으면 답하지 않거나, 허락받았을 때만 추정한다."""
    grounded: list[Step] = []
    loose: list[Step] = []
    for item in raw["steps"][:MAX_STEPS]:
        say = item["say"].strip()
        if not say:
            continue
        index = item["source"]
        source = sources[index] if 0 <= index < len(sources) else None
        if source and source.start_line <= item["from"] <= item["to"] <= source.end_line:
            grounded.append(Step(
                say, tuple(path), (item["from"], item["to"]) if index == 0 else None,
                (Evidence(source.path, item["from"], item["to"]),),
            ))
        else:
            loose.append(Step(say, tuple(path)))
    title = raw["title"].strip() or "답변"
    your_turn = raw["yourTurn"].strip() or None
    if grounded:
        return Reply("answered", Answer(title, tuple(grounded), your_turn))
    if allow_guess and loose:
        return Reply("guess", Answer(title, tuple(loose), your_turn))
    return Reply("noEvidence")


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
