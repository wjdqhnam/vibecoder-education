"""코드 조각 사이의 연결을 모델 없이 찾는다: 화면 코드의 HTTP 호출 → 서버의 라우트, 그리고 함수 호출."""
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from apps.analysis.domain.candidates import Candidate
from apps.analysis.domain.outline import Outline

HTTP, CALL = "http", "call"

_URL = re.compile(r"""["'`]((?:https?://[^/"'`]+)?/[A-Za-z0-9_\-./{}$:]*[A-Za-z0-9_}/])["'`]""")
_CALLS_HTTP = re.compile(r"\bfetch\(|\baxios\b|\burl\s*:|\.(get|post|put|patch|delete)\s*(<[^()]*>)?\(")
_METHOD = re.compile(r"""\.(get|post|put|patch|delete)\s*(?:<[^()]*>)?\(|method\s*:\s*["'](\w+)["']""", re.I)
# 같은 파일에 선언한 라우터 접두사 (FastAPI, Flask, Spring)
_PREFIX = re.compile(
    r"""(?:APIRouter|Blueprint)\([^)]*?(?:prefix|url_prefix)\s*=\s*["']([^"']*)["']"""
    r"""|@RequestMapping\(\s*(?:value\s*=\s*)?["']([^"']*)["']\s*\)\s*(?:public\s+)?class"""
)
_CLIENT_FILES = (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte", ".dart", ".swift", ".kt")


@dataclass(frozen=True)
class Link:
    source: str  # 후보 번호
    target: str
    kind: str


def _segments(url: str) -> list[str]:
    url = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
    return ["*" if re.search(r"^[:{$]", part) else part for part in url.split("/") if part]


def _body(text: str, start: int, end: int) -> str:
    return "\n".join(text.split("\n")[start - 1 : end])


def _method(code: str) -> str:
    found = next((m.group(1) or m.group(2) for m in _METHOD.finditer(code)), "")
    return found.upper() or ("GET" if re.search(r"\bfetch\(", code) else "")  # fetch는 방식이 없으면 GET


def _full_path(text: str, route: str) -> str:
    match = _PREFIX.search(text)
    prefix = (match.group(1) or match.group(2) or "") if match else ""
    return f"{prefix}/{route}"


def _client_functions(outline: Outline, texts: Mapping[str, str]) -> dict[str, dict[str, set[tuple[str, str]]]]:
    """주소를 직접 적은 함수: 이름 -> 속한 클래스 -> {(메서드, 주소)}. 자동 생성 클라이언트와 직접 만든 api 함수."""
    found: dict[str, dict[str, set[tuple[str, str]]]] = {}
    for item in outline.files:
        if not item.path.endswith(_CLIENT_FILES) or item.routes:
            continue
        for symbol in item.symbols:
            code = _body(texts[item.path], symbol.start_line, symbol.end_line)
            if symbol.kind == "class" or not _CALLS_HTTP.search(code):
                continue
            owner = next((c.name for c in item.symbols if c.kind == "class"
                          and c.start_line < symbol.start_line and symbol.end_line <= c.end_line), "")
            for url in _URL.findall(code):
                if _segments(url):
                    found.setdefault(symbol.name, {}).setdefault(owner, set()).add((_method(code), url))
    return found


def find_links(outline: Outline, texts: Mapping[str, str], found: tuple[Candidate, ...]) -> tuple[Link, ...]:
    by_path = {item.path: item for item in outline.files}
    functions = _client_functions(outline, texts)
    handlers = []
    for item in outline.files:
        for route in item.routes:
            near = [c for c in found if c.path == item.path and c.start_line - 4 <= route.line <= c.end_line]
            if near:  # 라우트를 등록하는 바깥 함수가 아니라 처리하는 코드
                handlers.append((route, min(near, key=lambda c: c.end_line - c.start_line)))

    def serving(method: str, url: str) -> Candidate | None:
        wanted = _segments(url)
        scored = []
        for route, candidate in handlers:
            have = _segments(_full_path(texts[candidate.path], route.path))
            if (method and route.method not in (method, "ANY")) or not have or len(have) > len(wanted):
                continue
            head, tail = wanted[: -len(have)], wanted[-len(have) :]
            if all(a == b or "*" in (a, b) for a, b in zip(have, tail)):
                same = sum(a == b for a, b in zip(have, tail))
                scored.append(((len(have), same, PurePosixPath(candidate.path).stem in head), candidate))
        if not scored:
            return None
        best = max(score for score, _ in scored)
        winners = [c for score, c in scored if score == best]
        return winners[0] if len(winners) == 1 else None  # 둘 이상이면 모르는 것으로 둔다

    links: dict[tuple[str, str], Link] = {}
    for a in found:
        code = _body(texts[a.path], a.start_line, a.end_line)
        if a.path.endswith(_CLIENT_FILES):
            calls = {(_method(code), url) for url in _URL.findall(code)} if _CALLS_HTTP.search(code) else set()
            for name, owners in functions.items():
                if name == a.name or not re.search(rf"\b{re.escape(name)}\s*[(<]", code):
                    continue
                for owner, urls in owners.items():
                    # 같은 이름이 여러 클래스에 있으면 '클래스.이름'으로 부른 것만 잇는다
                    if len(owners) == 1 or (owner and re.search(rf"\b{re.escape(owner)}\s*\.\s*{re.escape(name)}\b", code)):
                        calls |= urls
            for method, url in calls:
                target = serving(method, url)
                if target and target != a:
                    links[(a.id, target.id)] = Link(a.id, target.id, HTTP)
        reachable = {a.path, *by_path[a.path].references}
        for b in found:
            if b == a or b.path not in reachable or len(b.name) <= 2 or (a.id, b.id) in links:
                continue
            # 나를 감싸는 정의의 이름이 내 안에 나오는 것은 호출로 보지 않는다
            outer = a.path == b.path and b.start_line <= a.start_line and a.end_line <= b.end_line
            if not outer and re.search(rf"\b{re.escape(b.name)}\b", code):
                links[(a.id, b.id)] = Link(a.id, b.id, CALL)
    return tuple(links.values())


def neighbourhood(
    starts: tuple[str, ...], outline: Outline, found: tuple[Candidate, ...], links: tuple[Link, ...],
    texts: Mapping[str, str], budget: int,
) -> tuple[Candidate, ...]:
    """시작점에서 가까운 순서로 불리는 코드와 부르는 코드를 모은다. 글자 수 한도까지.

    남는 자리는 가져다 쓰는 파일의 코드로 채운다. 이름으로 확인하지 못한 연결(주입, 이벤트)도 모델이 볼 수 있어야 한다.
    """
    by_id = {c.id: c for c in found}
    ahead: dict[str, list[str]] = {}
    behind: dict[str, list[str]] = {}
    for link in links:
        ahead.setdefault(link.source, []).append(link.target)
        behind.setdefault(link.target, []).append(link.source)
    order: list[Candidate] = []
    seen: set[str] = set()
    frontier = [(0, number, start) for number, start in enumerate(starts)]
    count, size = len(frontier), 0
    references = {item.path: set(item.references) for item in outline.files}

    def length_of(unit: Candidate) -> int:
        return sum(len(line) + 6 for line in texts[unit.path].split("\n")[unit.start_line - 1 : unit.end_line])

    while frontier:
        frontier.sort()
        distance, _, current = frontier.pop(0)
        if current in seen or distance > 6:
            continue
        seen.add(current)
        unit = by_id[current]
        length = length_of(unit)
        if size + length > budget:
            continue
        size += length
        order.append(unit)
        # 부르는 쪽은 불리는 쪽보다 뒤로 미룬다
        for step, others in ((1, ahead.get(current, [])), (2, behind.get(current, []))):
            for other in others:
                frontier.append((distance + step, count, other))
                count += 1
    nearby = set().union(*(references.get(unit.path, set()) for unit in order)) if order else set()
    for unit in found:
        if unit.id not in seen and unit.path in nearby and size + length_of(unit) <= budget:
            size += length_of(unit)
            order.append(unit)
    return tuple(order)
