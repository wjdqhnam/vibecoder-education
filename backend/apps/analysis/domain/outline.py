"""저장소의 구조 분석 결과. 줄 번호는 1부터이다."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # function, class, method, type
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    line: int


@dataclass(frozen=True)
class Table:
    name: str
    line: int


@dataclass(frozen=True)
class ParsedFile:
    symbols: tuple[Symbol, ...] = ()
    imports: tuple[str, ...] = ()
    routes: tuple[Route, ...] = ()
    callbacks: tuple[Symbol, ...] = ()  # 이름 없이 넘긴 처리 함수


@dataclass(frozen=True)
class FileOutline:
    path: str
    language: str
    chars: int
    lines: int
    symbols: tuple[Symbol, ...] = ()
    references: tuple[str, ...] = ()  # 이 파일이 가져다 쓰는 저장소 안의 파일
    referenced_by: int = 0
    routes: tuple[Route, ...] = ()
    tables: tuple[Table, ...] = ()
    is_entry: bool = False
    is_config: bool = False
    is_test: bool = False
    score: int = 0
    callbacks: tuple[Symbol, ...] = ()


@dataclass(frozen=True)
class Outline:
    files: tuple[FileOutline, ...]  # 점수가 높은 순서
    selected: tuple[str, ...]  # 내용까지 LLM에 보낼 파일. 나머지는 경로와 심볼만 쓴다.
