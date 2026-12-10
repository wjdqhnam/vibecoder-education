"""import 문을 저장소 안의 파일과 연결한다. 연결하지 못하는 것(외부 패키지 등)은 버린다."""
import posixpath
import re
from collections.abc import Iterable

_JS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
_GO_MODULE = re.compile(r"^module\s+(\S+)", re.M)


class References:
    def __init__(self, paths: Iterable[str], go_mods: dict[str, str] | None = None) -> None:
        """go_mods: go.mod의 경로 -> 내용."""
        self._paths = set(paths)
        self._by_suffix: dict[str, list[str]] = {}
        for path in self._paths:
            parts = path.split("/")
            for start in range(len(parts)):
                self._by_suffix.setdefault("/".join(parts[start:]), []).append(path)
        self._go = []
        for mod_path, text in (go_mods or {}).items():
            found = _GO_MODULE.search(text)
            if found:
                self._go.append((found.group(1), posixpath.dirname(mod_path)))

    def resolve(self, language: str, importer: str, name: str) -> list[str]:
        folder = posixpath.dirname(importer)
        if language in ("javascript", "typescript", "tsx", "vue", "svelte"):
            return self._javascript(folder, name)
        if language == "python":
            return self._python(folder, name)
        if language in ("java", "kotlin"):
            return self._jvm(name)
        if language == "go":
            return self._golang(name)
        if language in ("c", "cpp"):
            return self._first(self._join(folder, name)) or self._nearest(name)
        if language == "ruby":
            if name.startswith("."):
                return self._first(self._join(folder, name + ".rb"))
            return self._nearest(f"lib/{name}.rb")
        if language == "php":
            if "\\" in name:
                parts = name.strip("\\").split("\\")
                return self._nearest("/".join(parts[1:] or parts) + ".php")
            return self._first(self._join(folder, name)) or self._nearest(name.lstrip("./"))
        if language == "rust":
            return self._rust(importer, name)
        return []

    def _join(self, folder: str, name: str) -> str:
        return posixpath.normpath(posixpath.join(folder, name))

    def _first(self, *candidates: str) -> list[str]:
        return next(([c] for c in candidates if c in self._paths), [])

    def _nearest(self, suffix: str) -> list[str]:
        """끝부분이 같은 파일 중 가장 얕은 것."""
        found = self._by_suffix.get(suffix)
        return [min(found, key=lambda p: (p.count("/"), p))] if found else []

    def _javascript(self, folder: str, name: str) -> list[str]:
        if name.startswith("."):
            bases = [self._join(folder, name)]
        elif name.startswith(("@/", "~/")):  # 흔한 경로 별칭. 프로젝트 루트나 src를 가리킨다.
            rest = name[2:]
            parts = folder.split("/") if folder else []
            roots = ["/".join(parts[:i]) for i in range(len(parts), -1, -1)]
            bases = [posixpath.join(root, prefix, rest) for root in roots for prefix in ("", "src")]
        else:
            return []
        for base in bases:
            stem = re.sub(r"\.[cm]?jsx?$", "", base)  # TS는 .js로 적고 .ts를 가리키기도 한다
            found = self._first(
                base, *(stem + e for e in _JS), *(base + e for e in _JS), *(f"{base}/index{e}" for e in _JS)
            )
            if found:
                return found
        return []

    def _python(self, folder: str, name: str) -> list[str]:
        if name.startswith("."):
            level = len(name) - len(name.lstrip("."))
            base = folder
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            rest = name.lstrip(".").replace(".", "/")
            target = posixpath.join(base, rest) if rest else base
            return self._first(f"{target}.py", posixpath.join(target, "__init__.py"))
        target = name.replace(".", "/")
        return (
            self._first(f"{target}.py", f"{target}/__init__.py")
            or self._nearest(f"{target}.py")
            or self._nearest(f"{target}/__init__.py")
        )

    def _jvm(self, name: str) -> list[str]:
        parts = name.split(".")
        for end in (len(parts), len(parts) - 1):  # static import는 마지막이 멤버 이름
            if end < 2 or parts[end - 1] == "*":
                continue
            base = "/".join(parts[:end])
            found = self._nearest(f"{base}.java") or self._nearest(f"{base}.kt")
            if found:
                return found
        return []

    def _golang(self, name: str) -> list[str]:
        for module, root in self._go:
            if name == module or name.startswith(module + "/"):
                folder = posixpath.join(root, name[len(module) :].lstrip("/")).rstrip("/")
                return sorted(
                    p for p in self._paths
                    if posixpath.dirname(p) == folder and p.endswith(".go") and not p.endswith("_test.go")
                )
        return []

    def _rust(self, importer: str, name: str) -> list[str]:
        folder = posixpath.dirname(importer)
        if name.startswith("mod:"):
            module = name[4:]
            if posixpath.basename(importer) not in ("main.rs", "lib.rs", "mod.rs"):
                folder = importer.removesuffix(".rs")
            return self._first(posixpath.join(folder, f"{module}.rs"), posixpath.join(folder, module, "mod.rs"))
        if not name.startswith("crate::"):
            return []
        parts = re.split(r"::|\{|\s", name[len("crate::") :])
        parts = [p for p in parts if p and p != "*"]
        for end in range(len(parts), 0, -1):
            base = "/".join(parts[:end])
            found = self._nearest(f"src/{base}.rs") or self._nearest(f"src/{base}/mod.rs")
            if found:
                return found
        return []
