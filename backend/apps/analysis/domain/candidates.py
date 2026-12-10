"""보여 줄 코드 조각의 후보. 줄 번호는 파서가 정하고, LLM은 후보의 번호만 고른다."""
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from apps.analysis.domain import files, languages
from apps.analysis.domain.outline import FileOutline, Outline

MIN_LINES = 4
WHOLE_FILE = 120
MAX_UNITS = 600
OUTSIDE_MIN = 6  # 함수 밖 코드가 조각이 되려면 필요한 줄 수 (빈 줄, 주석, 가져오기 제외)
OUTSIDE_SPLIT = 40  # 이만큼 길어진 뒤 빈 줄을 만나면 나눈다
OUTSIDE_MAX = 80  # 빈 줄이 없어도 여기서 나눈다 (화면에 보여 주는 최대 줄 수)
_NOISE = ("#", "//", "/*", "*", "--", "import ", "from ", "use ", "using ", "package ", "require(", "include ")


@dataclass(frozen=True)
class Candidate:
    id: str
    path: str
    name: str
    start_line: int
    end_line: int


def showable(item: FileOutline) -> bool:
    """테스트, 생성 코드, 설정 값, 문서는 보여 주지 않는다."""
    path = PurePosixPath(item.path)
    if item.is_test or item.is_config or languages.is_generated(path):
        return False
    return bool(item.tables) or files.is_source(path)


def build_units(outline: Outline, texts: Mapping[str, str]) -> tuple[Candidate, ...]:
    """데이터를 따라갈 때 쓰는 코드 조각: 모든 함수와 이름 없는 처리 함수. 타입 정의는 단계가 아니다."""
    found: list[Candidate] = []
    for item in outline.files:  # 점수순
        if not showable(item) or item.path not in texts:
            continue
        spans = sorted(
            {(s.start_line, s.end_line, s.name) for s in (*item.symbols, *item.callbacks)
             if s.kind in ("function", "method") and s.end_line - s.start_line >= 2}
        )
        # 함수가 없는 파일(화면 템플릿, 설정형 코드)은 파일 전체가 조각이다
        if not spans and MIN_LINES <= item.lines <= WHOLE_FILE and item.language not in ("css", "html", "other"):
            if not any(s.kind in ("class", "type") for s in item.symbols):
                spans = [(1, item.lines, PurePosixPath(item.path).name)]
        elif item.language not in ("css", "html", "other"):
            spans = sorted([*spans, *_outside(item, texts[item.path])])
        for start, end, name in spans:
            if len(found) == MAX_UNITS:
                return tuple(found)
            found.append(Candidate(f"u{len(found) + 1}", item.path, name, start, end))
    return tuple(found)


def _plain(line: str) -> bool:
    """빈 줄, 주석, 가져오기. 조각의 앞뒤에서 떼어 내고 분량에 세지 않는다."""
    return not line.strip() or line.lstrip().startswith(_NOISE)


def _outside(item: FileOutline, text: str) -> list[tuple[int, int, str]]:
    """함수나 클래스 밖에 바로 쓴 코드(스크립트의 본문, 학습 반복문). 길면 빈 줄에서 나눈다."""
    lines = text.split("\n")
    covered = [False] * (len(lines) + 2)
    for symbol in (*item.symbols, *item.callbacks):
        for number in range(max(symbol.start_line, 1), min(symbol.end_line, len(lines)) + 1):
            covered[number] = True
    chunks: list[tuple[int, int]] = []
    start = None
    for number in range(1, len(lines) + 2):
        free = number <= len(lines) and not covered[number]
        if start is None and free:
            start = number
        # 덩어리가 끝나거나, 충분히 길어졌을 때 빈 줄을 만나거나, 너무 길면 자른다
        size = number - start if start is not None else 0
        blank = free and not lines[number - 1].strip()
        if start is not None and (not free or (size >= OUTSIDE_SPLIT and blank) or size >= OUTSIDE_MAX):
            chunks.append((start, number - 1))
            start = number if free else None
    name = PurePosixPath(item.path).name
    found = []
    for first, last in chunks:
        while first <= last and _plain(lines[first - 1]):
            first += 1
        while last >= first and _plain(lines[last - 1]):
            last -= 1
        if first > last:
            continue
        if sum(not _plain(line) for line in lines[first - 1 : last]) >= OUTSIDE_MIN:
            found.append((first, last))
        elif found and not any(covered[found[-1][1] : first]):  # 나누고 남은 짧은 끝은 앞 조각에 붙인다
            found[-1] = (found[-1][0], last)
    return [(first, last, f"{name} {first}~{last}줄") for first, last in found]


def numbered(text: str, start: int, end: int) -> str:
    lines = text.split("\n")
    return "\n".join(f"{n}| {lines[n - 1].rstrip(chr(13))}" for n in range(start, min(end, len(lines)) + 1))


def excerpt(text: str, start: int, end: int) -> str:
    """화면에 보여 줄 원문 그대로의 줄."""
    return "\n".join(line.rstrip("\r") for line in text.split("\n")[start - 1 : end])
