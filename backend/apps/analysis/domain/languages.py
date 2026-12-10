"""언어 판별과, 이름·위치로 아는 파일의 역할."""
import re
from collections.abc import Iterable
from pathlib import PurePosixPath

_BY_SUFFIX = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx", ".java": "java",
    ".kt": "kotlin", ".kts": "kotlin", ".go": "go", ".cs": "csharp", ".php": "php", ".rb": "ruby",
    ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".hh": "cpp", ".swift": "swift", ".dart": "dart", ".scala": "scala", ".ex": "elixir", ".exs": "elixir",
    ".vue": "vue", ".svelte": "svelte", ".sql": "sql", ".prisma": "prisma", ".html": "html",
    ".css": "css", ".scss": "css", ".sh": "shell", ".ps1": "powershell", ".lua": "lua", ".zig": "zig",
}

_ENTRY_NAMES = {
    "main.py", "app.py", "manage.py", "__main__.py", "wsgi.py", "asgi.py", "main.ts", "main.js",
    "main.tsx", "main.jsx", "server.js", "server.ts", "app.js", "app.ts", "app.tsx", "app.jsx",
    "main.go", "main.rs", "lib.rs", "main.c", "main.cpp", "program.cs", "index.php", "config.ru",
    "main.dart", "main.swift",
}
# index는 흔한 이름이라 얕은 위치에서만 진입점으로 본다
_SHALLOW_ENTRY = {"index.js", "index.ts", "index.tsx", "index.jsx"}
_ENTRY_PATHS = re.compile(r"(^|/)(app/(page|layout)\.[jt]sx?|pages/(_app|index)\.[jt]sx?)$")
_CONFIG = re.compile(
    r"^(package\.json|tsconfig\.json|pyproject\.toml|requirements.*\.txt|setup\.py|go\.mod|cargo\.toml|pom\.xml"
    r"|(build|settings)\.gradle(\.kts)?|gemfile|composer\.json|pubspec\.yaml|dockerfile|(docker-)?compose.*\.ya?ml"
    r"|(next|vite|nuxt|svelte|webpack)\.config\.[cm]?[jt]s|application\.(ya?ml|properties)|.*\.csproj)$"
)
_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|e2e)/|(^|/)test_[^/]*\.(py|go)$|_test\.(go|py|rb)$|\.(test|spec)\.[cm]?[jt]sx?$"
    r"|Tests?\.(java|kt|cs)$"
)
# 도구가 만든 코드와 가져다 붙인 화면 부품. 본인이 설명할 핵심이 아니다.
_GENERATED = re.compile(r"\.(gen|generated|g)\.[^/]+$|(^|/)(generated|__generated__)/|_pb2\.py$|\.pb\.go$|\.d\.ts$|(^|/)components/ui/")


_CPP_SUFFIXES = (".cpp", ".cc", ".cxx", ".hpp", ".hh")


def has_cpp(paths: Iterable[str]) -> bool:
    return any(path.lower().endswith(_CPP_SUFFIXES) for path in paths)


def language_of(path: PurePosixPath, cpp_project: bool = False) -> str:
    """.h는 C와 C++이 함께 쓴다. C++ 파일이 있는 저장소에서는 C++로 읽는다."""
    suffix = path.suffix.lower()
    if suffix == ".h" and cpp_project:
        return "cpp"
    return _BY_SUFFIX.get(suffix, "other")


def is_test(path: PurePosixPath) -> bool:
    return bool(_TEST_PATH.search(path.as_posix()))


def is_generated(path: PurePosixPath) -> bool:
    return bool(_GENERATED.search(path.as_posix()))


def is_config(path: PurePosixPath) -> bool:
    return bool(_CONFIG.match(path.name.lower()))


def is_readme(path: PurePosixPath) -> bool:
    return path.name.lower().startswith("readme")


def is_entry(path: PurePosixPath) -> bool:
    name = path.name.lower()
    # components 아래의 Main.tsx 같은 것은 화면 부품이다
    if is_test(path) or "components" in path.parts:
        return False
    if name in _ENTRY_NAMES or (name in _SHALLOW_ENTRY and len(path.parts) <= 2):
        return True
    return bool(_ENTRY_PATHS.search(path.as_posix())) or path.name.endswith(("Application.java", "Application.kt"))
