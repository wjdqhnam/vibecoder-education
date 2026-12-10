"""구조 분석과 파일 선별. LLM과 네트워크 없이 돈다."""
from threading import Event

import pytest
import tree_sitter_language_pack as pack
import tree_sitter_python
from tree_sitter import Language

from apps.analysis.adapter.outbound.language_pack_parser import LanguagePackParser
from apps.analysis.adapter.outbound.tree_sitter_parser import TreeSitterParser
from apps.analysis.app.outline_builder import OutlineBuilder

parser = TreeSitterParser()


def outline(tmp_path, texts: dict[str, str]):
    for name, text in texts.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    result = OutlineBuilder(parser).build(tmp_path, tuple(sorted(texts)), Event())
    return result, {item.path: item for item in result.files}


# (언어, 코드, 있어야 하는 심볼, 있어야 하는 import)
CASES = [
    ("python", "import os\nfrom .db import models\nclass A:\n    def f(self):\n        pass\n", {"A", "f"}, {".db.models"}),
    ("javascript", "import x from './a'\nconst b = require('./b')\nconst g = async () => {}\nclass C { m() {} }\n",
     {"g", "C", "m"}, {"./a", "./b"}),
    ("typescript", "export * from './z'\ninterface I {}\ntype T = number\nexport function f() {}\n", {"I", "T", "f"}, {"./z"}),
    ("tsx", "export default function Page() {\n  return <div />\n}\n", {"Page"}, set()),
    ("java", "import a.b.C;\npublic class X {\n  public void f() {}\n}\n", {"X", "f"}, {"a.b.C"}),
    ("kotlin", "import a.b.C\n\nclass X {\n    fun f() {}\n}\n", {"X", "f"}, {"a.b.C"}),
    ("go", 'package main\nimport "app/db"\ntype T struct{}\nfunc main() {}\n', {"T", "main"}, {"app/db"}),
    ("csharp", "using A.B;\nclass X { void F() {} }\n", {"X", "F"}, {"A.B"}),
    ("php", "<?php\nuse App\\Models\\User;\nrequire_once 'x.php';\nclass X { function f() {} }\n",
     {"X", "f"}, {"App\\Models\\User", "x.php"}),
    ("ruby", "require_relative 'a'\nclass X\n  def f; end\nend\n", {"X", "f"}, {"./a"}),
    ("rust", "use crate::a::B;\nmod c;\nstruct S;\nfn main() {}\n", {"S", "main"}, {"crate::a::B", "mod:c"}),
    ("c", '#include "a.h"\n#include <stdio.h>\nint main() { return 0; }\n', {"main"}, {"a.h"}),
    ("cpp", '#include "a.hpp"\nclass X { void f() {} };\n', {"X", "f"}, {"a.hpp"}),
]


@pytest.mark.parametrize("language, code, symbols, imports", CASES, ids=[c[0] for c in CASES])
def test_symbols_and_imports(language, code, symbols, imports):
    parsed = parser.parse(language, code)
    assert symbols <= {s.name for s in parsed.symbols}
    assert imports <= set(parsed.imports)
    if language == "c":
        assert "stdio.h" not in parsed.imports


def test_symbol_line_range():
    symbol = parser.parse("python", "x = 1\n\ndef f():\n    a = 1\n    return a\n").symbols[0]
    assert (symbol.start_line, symbol.end_line) == (3, 5)


@pytest.mark.parametrize(
    "language, code, expected",
    [
        ("python", "@app.get('/x')\ndef f(): pass\n@bp.route('/y')\ndef g(): pass\n", [("GET", "/x"), ("ANY", "/y")]),
        ("javascript", "router.post('/join', handler)\ncache.get('/not-a-route')\n", [("POST", "/join")]),
        ("java", '@RestController\nclass X {\n  @GetMapping("/y")\n  void f() {}\n}\n', [("GET", "/y")]),
        ("go", 'package main\nfunc main() { r.GET("/z", h) }\n', [("GET", "/z")]),
    ],
)
def test_routes(language, code, expected):
    assert [(r.method, r.path) for r in parser.parse(language, code).routes] == expected


def test_next_routes_tables_and_alias_references(tmp_path):
    _, files = outline(
        tmp_path,
        {
            "app/api/groups/[id]/route.ts": "import { db } from '@/lib/db'\nexport async function POST() {}\n",
            "lib/db.ts": "export const db = 1\n",
            "prisma/schema.prisma": "model Group {\n  id String @id\n}\n",
            "db/init.sql": "CREATE TABLE IF NOT EXISTS members (id int);\n",
        },
    )
    route = files["app/api/groups/[id]/route.ts"]
    assert [(r.method, r.path) for r in route.routes] == [("POST", "/api/groups/[id]")]
    assert route.references == ("lib/db.ts",)
    assert files["lib/db.ts"].referenced_by == 1
    assert [t.name for t in files["prisma/schema.prisma"].tables] == ["Group"]
    assert [t.name for t in files["db/init.sql"].tables] == ["members"]


@pytest.mark.parametrize(
    "texts, importer, target",
    [
        ({"app/main.py": "from app import db\n", "app/db.py": "x = 1\n"}, "app/main.py", "app/db.py"),
        ({"pkg/a.py": "from .b import c\n", "pkg/b.py": "c = 1\n"}, "pkg/a.py", "pkg/b.py"),
        ({"go.mod": "module ex.com/app\n", "main.go": 'package main\nimport "ex.com/app/db"\n',
          "db/db.go": "package db\n"}, "main.go", "db/db.go"),
        ({"src/main/java/a/App.java": "import a.Repo;\nclass App {}\n", "src/main/java/a/Repo.java": "class Repo {}\n"},
         "src/main/java/a/App.java", "src/main/java/a/Repo.java"),
        ({"src/main.rs": "mod db;\n", "src/db.rs": "pub fn f() {}\n"}, "src/main.rs", "src/db.rs"),
        ({"src/a.ts": "import b from './b.js'\n", "src/b.ts": "export default 1\n"}, "src/a.ts", "src/b.ts"),
    ],
)
def test_references(tmp_path, texts, importer, target):
    _, files = outline(tmp_path, texts)
    assert target in files[importer].references


def test_small_repository_is_sent_whole_without_documents(tmp_path):
    result, _ = outline(
        tmp_path,
        {"main.py": "x = 1\n", "util.py": "y = 2\n", "README.md": "hi", "package.json": "{}", "data.csv": "a,b"},
    )
    assert set(result.selected) == {"main.py", "util.py", "README.md", "package.json"}


def test_large_repository_keeps_core_files_within_budget(tmp_path):
    filler = "def helper():\n    return 1\n" * 1500  # 파일 하나가 약 4만 자
    texts = {f"lib/helper{i}.py": filler for i in range(6)}
    texts["main.py"] = "from lib import service\n" + "x = 1\n" * 100
    texts["lib/service.py"] = "@app.post('/login')\ndef login(): pass\n"
    texts["tests/test_main.py"] = filler
    result, files = outline(tmp_path, texts)
    assert set(result.selected[:2]) == {"main.py", "lib/service.py"}
    assert sum(files[p].chars for p in result.selected) <= 100_000
    assert len(result.selected) < len(texts)
    assert "tests/test_main.py" not in result.selected
    assert files["main.py"].is_entry


def test_language_without_parser_does_not_fail(tmp_path):
    result, files = outline(
        tmp_path, {"build.nim": "const x = 1\n", "src/main.nim": "proc main() = discard\n", "x.unknown": "???\n"}
    )
    assert files["src/main.nim"].language == "other"
    assert files["src/main.nim"].symbols == ()
    assert set(result.selected) == {"build.nim", "src/main.nim", "x.unknown"}


def test_broken_code_does_not_fail(tmp_path):
    outline(tmp_path, {"a.py": "def (:\n", "b.ts": "class {{{{\n", "c.java": "\x01\x02", "empty.go": ""})


def test_tests_generated_code_and_ui_parts_rank_below_app_code(tmp_path):
    texts = {f"src/pages/p{i}.tsx": "import b from '../components/ui/button'" for i in range(8)}
    texts["src/components/ui/button.tsx"] = "export const Button = () => null"
    texts["src/client/types.gen.ts"] = "export type Login = {}"
    texts["src/components/Sidebar/Main.tsx"] = "export const Main = () => null"
    texts["src/models.ts"] = "export type Group = {}"
    texts["common/test_helpers.go"] = "package common"
    result, files = outline(tmp_path, texts)
    order = [item.path for item in result.files]
    for low in ("src/components/ui/button.tsx", "src/client/types.gen.ts", "common/test_helpers.go"):
        assert order.index("src/models.ts") < order.index(low)
    assert not files["src/components/Sidebar/Main.tsx"].is_entry
    assert files["common/test_helpers.go"].is_test


@pytest.mark.parametrize("name", ["Group.vue", "Group.svelte"])
def test_component_script_is_read_with_line_numbers(tmp_path, name):
    component = (
        "<template>\n  <button @click=\"join\">join</button>\n</template>\n"
        "<script setup lang=\"ts\">\nimport api from './api'\nfunction join() {\n  api()\n}\n</script>\n"
        "<style>\nbutton { color: red }\n</style>\n"
    )
    _, files = outline(tmp_path, {name: component, "api.ts": "export default function api() {}\n"})
    assert [(s.name, s.start_line, s.end_line) for s in files[name].symbols] == [("join", 6, 8)]
    assert files[name].references == ("api.ts",)


@pytest.mark.parametrize("extra, expected", [({"main.cpp": "int main() {}\n"}, "cpp"), ({}, "c")])
def test_header_language_follows_the_repository(tmp_path, extra, expected):
    _, files = outline(tmp_path, {"a.h": "class A {\n  void f() {}\n};\n", **extra})
    assert files["a.h"].language == expected
    assert ("A" in {s.name for s in files["a.h"].symbols}) == (expected == "cpp")


# 내려받은 파서 없이도 돌도록, 설치된 Python 문법과 여기 적은 tags query로 추출 규칙을 확인한다
PYTHON_TAGS = """
(class_definition name: (identifier) @name) @definition.class
(function_definition name: (identifier) @name) @definition.function
(assignment left: (identifier) @name) @definition.constant
"""


def python_grammar(_name):
    return Language(tree_sitter_python.language())


def test_language_pack_keeps_definitions_and_drops_variables():
    pack_parser = LanguagePackParser(load=python_grammar, query_of=lambda _: PYTHON_TAGS)
    parsed = pack_parser.parse("lua", "LIMIT = 3\n\nclass A:\n    def f(self):\n        x = 1\n        return x\n")
    assert [(s.name, s.start_line, s.end_line) for s in parsed.symbols] == [("A", 3, 6), ("f", 4, 6)]


def test_missing_parser_does_not_fail():
    def missing(_name):
        raise pack.CacheMissError("not downloaded")

    fallback = LanguagePackParser(load=missing)
    assert fallback.parse("swift", "func f() {}") is None
    assert TreeSitterParser(fallback=fallback).parse("swift", "func f() {}") is None
    assert fallback.parse("other", "x") is None
