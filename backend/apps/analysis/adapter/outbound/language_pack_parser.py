"""전용 파서가 없는 언어는 tree-sitter-language-pack의 문법과 tags query로 심볼만 뽑는다.

파서 파일은 서버 이미지를 만들 때 미리 받는다. 실행 중에는 내려받지 않는다.

    python -m apps.analysis.adapter.outbound.language_pack_parser
"""
import logging
from collections.abc import Callable

import tree_sitter_language_pack as pack
from tree_sitter import Language, Node, Parser, Query, QueryCursor

from apps.analysis.app.ports.output import CodeParser
from apps.analysis.domain.outline import ParsedFile, Symbol

logger = logging.getLogger(__name__)

# 우리 언어 이름 -> pack의 이름. 실제 저장소로 확인한 언어만 넣는다.
LANGUAGES = {
    "swift": "swift", "dart": "dart", "scala": "scala", "elixir": "elixir",
    "lua": "lua", "zig": "zig", "shell": "bash",
}
# tags query의 정의 종류 -> 심볼 종류. 변수, 상수, 필드는 뺀다.
_KINDS = {
    "function": "function", "macro": "function", "method": "method", "constructor": "method",
    "class": "class", "module": "class", "interface": "type", "type": "type", "enum": "type",
}


def _cached(name: str) -> Language:
    return pack.Pack.new().language_cache_only(name)


def _end_line(node: Node) -> int:
    """Dart 문법은 함수의 머리와 본문이 형제라서, 본문까지 이어 붙인다."""
    current = node
    while current.next_named_sibling is None and current.parent and current.parent.start_point == current.start_point:
        current = current.parent
    body = current.next_named_sibling
    return (body if body is not None and body.type == "function_body" else node).end_point[0] + 1


class LanguagePackParser(CodeParser):
    def __init__(
        self,
        load: Callable[[str], Language] = _cached,
        query_of: Callable[[str], str | None] = pack.get_tags_query,
    ) -> None:
        self._load = load
        self._query_of = query_of
        self._ready: dict[str, tuple[Language, Query] | None] = {}

    def parse(self, language: str, text: str) -> ParsedFile | None:
        name = LANGUAGES.get(language)
        if name is None:
            return None
        if name not in self._ready:
            self._ready[name] = self._prepare(name)
        if self._ready[name] is None:
            return None
        grammar, query = self._ready[name]
        root = Parser(grammar).parse(text.encode("utf-8")).root_node

        found: dict[tuple[str, int], Symbol] = {}
        for _, captures in QueryCursor(query).matches(root):
            definition = next((key for key in captures if key.startswith("definition.")), None)
            kind = _KINDS.get(definition.partition(".")[2]) if definition else None
            if not kind or not captures.get("name"):
                continue
            node = captures[definition][0]
            symbol = captures["name"][0].text.decode("utf-8", "replace")
            start = node.start_point[0] + 1
            found.setdefault((symbol, start), Symbol(symbol, kind, start, _end_line(node)))
        return ParsedFile(symbols=tuple(sorted(found.values(), key=lambda s: s.start_line)))

    def _prepare(self, name: str) -> tuple[Language, Query] | None:
        try:
            grammar = self._load(name)
            source = self._query_of(name)
            return (grammar, Query(grammar, source)) if source else None
        except Exception as error:  # 파서가 없어도 분석은 계속한다
            logger.warning("parser unavailable language=%s error=%s", name, type(error).__name__)
            return None


if __name__ == "__main__":
    count = pack.Pack.new().download(list(LANGUAGES.values()))
    print(f"{count} parsers ready in {pack.Pack.new().cache_dir()}")
