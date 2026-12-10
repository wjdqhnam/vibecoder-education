"""읽은 파일에서 구조를 만들고, 점수를 매겨 보낼 파일을 고른다."""
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import PurePosixPath

from apps.analysis.domain import files, languages
from apps.analysis.domain.outline import FileOutline, Outline, ParsedFile, Route, Table
from apps.analysis.domain.references import References

# 코드가 이 글자 수 이하면 전부 보낸다. 넘으면 점수순으로 이만큼 담는다.
SELECT_CHARS = 100_000

_HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_PRISMA_MODEL = re.compile(r"^\s*model\s+(\w+)\s*\{", re.M)
_SQL_TABLE = re.compile(r"(?im)^\s*create\s+table\s+(?:if\s+not\s+exists\s+)?[`\"\[]?([\w.]+)")
_DOMAIN_WORDS = re.compile(r"(?i)model|schema|service|route|controller|handler|repository|store")
_CORE_WORDS = re.compile(r"(?i)auth|login|session|token|permission|payment|order|transaction|lock|queue|middleware|security")


def _tables(language: str, text: str) -> tuple[Table, ...]:
    pattern = {"prisma": _PRISMA_MODEL, "sql": _SQL_TABLE}.get(language)
    if not pattern:
        return ()
    return tuple(Table(m.group(1), text.count("\n", 0, m.start(1)) + 1) for m in pattern.finditer(text))


def _next_routes(path: PurePosixPath, parsed: ParsedFile) -> tuple[Route, ...]:
    """Next.js는 파일 위치가 주소다."""
    parts = path.parts
    if path.stem == "route" and "app" in parts:
        segments = [p for p in parts[parts.index("app") + 1 : -1] if not p.startswith("(")]
        url = "/" + "/".join(segments)
        return tuple(Route(s.name, url, s.start_line) for s in parsed.symbols if s.name in _HTTP_METHODS)
    for index in range(len(parts) - 2):
        if parts[index : index + 2] == ("pages", "api"):
            segments = list(parts[index + 1 : -1]) + ([] if path.stem == "index" else [path.stem])
            return (Route("ANY", "/" + "/".join(segments), 1),)
    return ()


def _score(item: FileOutline, path: PurePosixPath) -> int:
    score = 10
    score += min(item.referenced_by * 5, 40)
    score += min(len(item.references) * 2, 10)
    # 테스트와 생성 코드는 안에 라우트나 인증 이름이 있어도 핵심으로 치지 않는다
    if item.is_test or languages.is_generated(path):
        return score - 40
    score += 50 if item.is_entry else 0
    score += 30 + min(len(item.routes), 10) if item.routes else 0
    score += 30 if item.tables else 0
    score += 20 if item.is_config else 0
    score += 15 if languages.is_readme(path) else 0
    names = item.path + " " + " ".join(s.name for s in item.symbols)
    score += 15 if _CORE_WORDS.search(names) else 0
    score += 10 if _DOMAIN_WORDS.search(item.path) else 0
    score -= 10 if "migrations" in path.parts else 0
    score -= 10 if item.language in ("css", "html", "other") else 0
    return score


def _wanted(item: FileOutline) -> bool:
    """내용을 보낼 후보. 문서와 데이터 파일은 설정과 README만."""
    path = PurePosixPath(item.path)
    return files.is_source(path) or item.is_config or languages.is_readme(path) or bool(item.tables)


def select(outlines: tuple[FileOutline, ...], budget: int = SELECT_CHARS) -> tuple[str, ...]:
    chosen, used = [], 0
    for item in outlines:  # 점수순
        if _wanted(item) and used + item.chars <= budget:
            chosen.append(item.path)
            used += item.chars
    return tuple(chosen)


def build_outline(texts: Mapping[str, str], parsed: Mapping[str, ParsedFile], budget: int = SELECT_CHARS) -> Outline:
    """texts: 경로 -> 내용. parsed: 파서가 읽은 파일만 있다."""
    resolver = References(texts, {p: t for p, t in texts.items() if PurePosixPath(p).name == "go.mod"})
    items: list[FileOutline] = []
    cpp_project = languages.has_cpp(texts)
    for name, text in texts.items():
        path = PurePosixPath(name)
        language = languages.language_of(path, cpp_project)
        found = parsed.get(name, ParsedFile())
        references = {t for imported in found.imports for t in resolver.resolve(language, name, imported)} - {name}
        has_main = language in ("go", "rust", "c", "cpp", "java", "kotlin") and any(
            s.name == "main" for s in found.symbols
        )
        items.append(
            FileOutline(
                path=name,
                language=language,
                chars=len(text),
                lines=text.count("\n") + (not text.endswith("\n") and bool(text)),
                symbols=found.symbols,
                callbacks=found.callbacks,
                references=tuple(sorted(references)),
                routes=found.routes + _next_routes(path, found),
                tables=_tables(language, text),
                is_entry=languages.is_entry(path) or (has_main and not languages.is_test(path)),
                is_config=languages.is_config(path),
                is_test=languages.is_test(path),
            )
        )

    referenced = Counter(target for item in items for target in item.references)
    scored = []
    for item in items:
        item = replace(item, referenced_by=referenced[item.path])
        scored.append(replace(item, score=_score(item, PurePosixPath(item.path))))
    ordered = tuple(sorted(scored, key=lambda i: (-i.score, i.path.count("/"), i.path)))
    return Outline(files=ordered, selected=select(ordered, budget))
