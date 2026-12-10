"""작업 폴더의 파일을 읽어 구조를 만든다."""
from pathlib import Path
from threading import Event

from apps.analysis.app.ports.output import CodeParser
from apps.analysis.domain import languages, structure
from apps.analysis.domain.outline import Outline


class OutlineBuilder:
    def __init__(self, parser: CodeParser) -> None:
        self._parser = parser

    def build(self, folder: Path, paths: tuple[str, ...], stop: Event) -> Outline:
        texts, parsed = {}, {}
        cpp_project = languages.has_cpp(paths)
        for path in paths:
            if stop.is_set():
                break
            text = (folder / path).read_text(encoding="utf-8")
            texts[path] = text
            result = self._parser.parse(languages.language_of(Path(path), cpp_project), text)
            if result is not None:
                parsed[path] = result
        return structure.build_outline(texts, parsed)
