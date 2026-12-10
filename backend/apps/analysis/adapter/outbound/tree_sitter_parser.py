"""tree-sitter로 심볼, import, 라우트를 뽑는다. 파서가 없는 언어는 fallback에 맡긴다."""
import re
from collections.abc import Iterator
from importlib import import_module

from tree_sitter import Language, Node, Parser

from apps.analysis.app.ports.output import CodeParser
from apps.analysis.domain.outline import ParsedFile, Route, Symbol

_GRAMMARS = {
    "python": ("tree_sitter_python", "language"),
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "java": ("tree_sitter_java", "language"),
    "kotlin": ("tree_sitter_kotlin", "language"),
    "go": ("tree_sitter_go", "language"),
    "csharp": ("tree_sitter_c_sharp", "language"),
    "php": ("tree_sitter_php", "language_php"),
    "ruby": ("tree_sitter_ruby", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "c": ("tree_sitter_c", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
}

# 문법 노드 종류 -> 심볼 종류. 언어가 달라도 이름이 겹치면 뜻이 같다.
_SYMBOLS = {
    "function_definition": "function", "function_declaration": "function", "function_item": "function",
    "generator_function_declaration": "function", "method_definition": "method", "method_declaration": "method",
    "constructor_declaration": "method", "method": "method", "singleton_method": "method",
    "class_definition": "class", "class_declaration": "class", "class": "class", "class_specifier": "class",
    "object_declaration": "class", "module": "class", "record_declaration": "class", "struct_declaration": "class",
    "struct_item": "class", "struct_specifier": "class", "trait_declaration": "class",
    "interface_declaration": "type", "type_alias_declaration": "type", "enum_declaration": "type",
    "type_spec": "type", "enum_item": "type", "trait_item": "type",
}
# 호출에 바로 넘기는 함수: router.get('/x', async () => {}), bot.on('message', function () {})
_INLINE = ("arrow_function", "function_expression", "func_literal", "lambda_literal", "anonymous_function")
_ARGUMENTS = ("arguments", "argument_list", "value_arguments")
_VERBS = {"get", "post", "put", "patch", "delete"}
_SPRING = {
    "GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE", "RequestMapping": "ANY",
}


_SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.S)


def _only_script(text: str) -> str:
    """Vue, Svelte에서 <script> 밖을 공백으로 바꾼다. 줄 번호는 그대로 남는다."""
    parts, last = [], 0
    for match in _SCRIPT.finditer(text):
        start, end = match.span(1)
        parts += [re.sub(r"[^\r\n]", " ", text[last:start]), text[start:end]]
        last = end
    parts.append(re.sub(r"[^\r\n]", " ", text[last:]))
    return "".join(parts)


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node and node.text else ""


def _walk(root: Node) -> Iterator[Node]:
    stack = [root]
    while stack:  # 깊게 중첩된 코드에서 재귀 한도를 넘지 않게 반복문으로 돈다
        node = stack.pop()
        yield node
        stack.extend(reversed(node.named_children))


def _string(node: Node | None) -> str | None:
    """문자열 리터럴의 내용. 문자열이 아니면 None."""
    if node is None or "string" not in node.type:
        return None
    text = _text(node).lstrip("rRbBuUfF@$")
    return text[1:-1] if len(text) >= 2 and text[0] in "\"'`" else None


def _arguments(call: Node) -> list[Node]:
    found = call.child_by_field_name("arguments")
    return list(found.named_children) if found else []


def _find(node: Node, *types: str) -> Node | None:
    return next((child for child in _walk(node) if child.type in types), None)


class TreeSitterParser(CodeParser):
    def __init__(self, fallback: CodeParser | None = None) -> None:
        self._languages: dict[str, Language] = {}
        self._fallback = fallback

    def parse(self, language: str, text: str) -> ParsedFile | None:
        if language in ("vue", "svelte"):
            language, text = "typescript", _only_script(text)
        if language not in _GRAMMARS:
            return self._fallback.parse(language, text) if self._fallback else None
        if language not in self._languages:
            module, function = _GRAMMARS[language]
            self._languages[language] = Language(getattr(import_module(module), function)())
        root = Parser(self._languages[language]).parse(text.encode("utf-8")).root_node

        symbols: list[Symbol] = []
        imports: list[str] = []
        routes: list[Route] = []
        callbacks: list[Symbol] = []
        for node in _walk(root):
            callback = self._callback(node)
            if callback:
                callbacks.append(callback)
            symbol = self._symbol(language, node, root)
            if symbol:
                symbols.append(symbol)
            imports.extend(name for name in self._imports(language, node) if name)
            route = self._route(language, node)
            if route:
                routes.append(route)
        return ParsedFile(tuple(symbols), tuple(dict.fromkeys(imports)), tuple(routes), tuple(callbacks))

    def _symbol(self, language: str, node: Node, root: Node) -> Symbol | None:
        kind = _SYMBOLS.get(node.type)
        name = ""
        if node.type == "variable_declarator":  # const f = () => {}
            value = node.child_by_field_name("value")
            if value and value.type in ("arrow_function", "function_expression", "class"):
                kind, name = "function", _text(node.child_by_field_name("name"))
        elif kind and node != root:
            name = _text(node.child_by_field_name("name"))
            if not name and language in ("c", "cpp") and node.type == "function_definition":
                declarator = _find(node, "function_declarator")
                name = _text(declarator.child_by_field_name("declarator")) if declarator else ""
            if node.type in ("struct_specifier", "class_specifier") and not node.child_by_field_name("body"):
                return None  # 선언이 아니라 타입을 쓰는 곳
        if not name:
            return None
        return Symbol(name, kind, node.start_point[0] + 1, node.end_point[0] + 1)

    def _callback(self, node: Node) -> Symbol | None:
        """이름 없는 함수는 어디에 넘기는지로 이름을 붙인다. 범위는 그 호출 전체다."""
        parent = node.parent
        if node.type not in _INLINE or parent is None:
            return None
        if parent.type == "assignment_expression":  # exports.handler = async () => {}
            name, outer = _text(parent.child_by_field_name("left")), parent
        elif parent.type in _ARGUMENTS and parent.parent is not None:
            outer = parent.parent
            callee = _text(outer.child_by_field_name("function")).split("(")[0][-40:]
            label = next((s for s in map(_string, parent.named_children) if s), "")
            name = f"{callee} {label}" if callee and label else ""
        else:
            return None
        if not name:
            return None
        return Symbol(name, "function", outer.start_point[0] + 1, node.end_point[0] + 1)

    def _imports(self, language: str, node: Node) -> list[str]:
        kind = node.type
        if language == "python":
            if kind == "import_statement":
                return [_text(n.child_by_field_name("name") or n) for n in node.children_by_field_name("name")]
            if kind == "import_from_statement":
                module = _text(node.child_by_field_name("module_name"))
                names = [_text(n.child_by_field_name("name") or n) for n in node.children_by_field_name("name")]
                # from a import b에서 b가 모듈일 수도 있다
                separator = "" if module.endswith(".") else "."
                return [module, *(module + separator + n for n in names)]
        elif language in ("javascript", "typescript", "tsx"):
            if kind in ("import_statement", "export_statement"):
                return [_string(node.child_by_field_name("source")) or ""]
            if kind == "call_expression" and _text(node.child_by_field_name("function")) in ("require", "import"):
                arguments = _arguments(node)
                return [_string(arguments[0]) or ""] if arguments else []
        elif language == "java" and kind == "import_declaration":
            return [_text(node).removeprefix("import").replace("static ", "").strip(" ;\n")]
        elif language == "kotlin" and kind == "import":
            return [_text(_find(node, "qualified_identifier"))]
        elif language == "go" and kind == "import_spec":
            return [_string(node.child_by_field_name("path")) or ""]
        elif language == "csharp" and kind == "using_directive":
            return [_text(node).removeprefix("using").strip(" ;\n")]
        elif language == "php":
            if kind == "namespace_use_clause":
                return [_text(_find(node, "qualified_name", "name"))]
            if kind.startswith(("require", "include")) and kind.endswith("expression"):
                found = _find(node, "string", "encapsed_string")
                return [_string(found) or ""]
        elif language == "ruby" and kind == "call":
            method = _text(node.child_by_field_name("method"))
            arguments = _arguments(node)
            if method in ("require", "require_relative") and arguments:
                name = _string(arguments[0]) or ""
                return [f"./{name}" if name and method == "require_relative" and not name.startswith(".") else name]
        elif language == "rust":
            if kind == "use_declaration":
                return [_text(node.child_by_field_name("argument"))]
            if kind == "mod_item" and not node.child_by_field_name("body"):
                return [f"mod:{_text(node.child_by_field_name('name'))}"]
        elif language in ("c", "cpp") and kind == "preproc_include":
            return [_string(node.child_by_field_name("path")) or ""]  # <...>는 문자열이 아니라 빠진다
        return []

    def _route(self, language: str, node: Node) -> Route | None:
        line = node.start_point[0] + 1
        if language == "python" and node.type == "decorator":
            call = _find(node, "call")
            if not call:
                return None
            verb = _text(call.child_by_field_name("function")).rsplit(".", 1)[-1]
            arguments = _arguments(call)
            path = _string(arguments[0]) if arguments else None
            if verb in _VERBS | {"route", "websocket", "api_route"} and path is not None:
                return Route(verb.upper() if verb in _VERBS else "ANY", path, line)
        elif language in ("javascript", "typescript", "tsx", "go") and node.type == "call_expression":
            function = node.child_by_field_name("function")
            if not function or function.type not in ("member_expression", "selector_expression"):
                return None
            verb = _text(function.child_by_field_name("property") or function.child_by_field_name("field"))
            arguments = _arguments(node)
            # map.get("/x")처럼 처리기가 없는 호출은 라우트가 아니다
            path = _string(arguments[0]) if len(arguments) >= 2 else None
            known = verb.lower() in _VERBS or verb in ("all", "HandleFunc", "Any")
            if known and path is not None and path.startswith("/"):
                return Route(verb.upper() if verb.lower() in _VERBS else "ANY", path, line)
        elif language in ("java", "kotlin") and node.type in ("annotation", "marker_annotation"):
            name = node.child_by_field_name("name") or _find(node, "user_type")
            method = _SPRING.get(_text(name))
            if method:
                return Route(method, _string(_find(node, "string_literal")) or "", line)
        return None
