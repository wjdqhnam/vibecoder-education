"""화면의 호출과 서버의 라우트를 코드만으로 잇는다."""
from threading import Event

from apps.analysis.adapter.outbound.tree_sitter_parser import TreeSitterParser
from apps.analysis.app.outline_builder import OutlineBuilder
from apps.analysis.domain import candidates as snippets
from apps.analysis.domain.links import CALL, HTTP, find_links

SOURCES = {
    "web/client.ts": """export class Users {
  static remove(id: string) {
    return client.delete({ url: '/api/v1/users/{id}' })
  }
}
export class Items {
  static remove(id: string) {
    return client.delete({ url: '/api/v1/items/{id}' })
  }
}
""",
    "web/page.tsx": """import { Items } from "./client"

export function onDelete(id: string) {
  const done = true
  return Items.remove(id)
}

export async function load() {
  const url = "/api/v1/items/"
  return fetch("/api/v1/items/")
}
""",
    "server/items.py": """from fastapi import APIRouter

from server.store import erase

router = APIRouter(prefix="/items")


@router.get("/")
def read_items():
    rows = []
    rows.sort()
    return rows


@router.delete("/{id}")
def delete_item(id: str):
    erase(id)
    done = True
    return done
""",
    "server/users.py": """from fastapi import APIRouter

router = APIRouter(prefix="/users")


@router.delete("/{id}")
def delete_user(id: str):
    first = id
    second = first
    return second
""",
    "server/store.py": """def erase(id):
    first = id
    second = first
    return second
""",
}


def test_screen_calls_reach_the_matching_route_and_function(tmp_path):
    for name, text in SOURCES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, tuple(sorted(SOURCES)), Event())
    found = snippets.build_units(outline, SOURCES)
    names = {c.id: c.name for c in found}
    links = {(names[l.source], names[l.target], l.kind) for l in find_links(outline, SOURCES, found)}

    # 같은 이름 remove가 두 클래스에 있어도 부른 클래스의 주소로만 잇는다
    assert ("onDelete", "delete_item", HTTP) in links
    assert ("onDelete", "delete_user", HTTP) not in links
    assert ("load", "read_items", HTTP) in links
    assert ("delete_item", "erase", CALL) in links


def test_handler_written_without_a_name_becomes_a_unit_of_its_own(tmp_path):
    sources = {
        "server/app.ts": """import { listArticles } from "./service"
const router = Router()

router.get('/articles', auth.optional, async (req, res) => {
  const found = await listArticles(req.query)
  res.json(found)
})

router.post('/articles', async (req, res) => {
  res.status(201)
  res.json({})
})
""",
        "server/service.ts": """export async function listArticles(query: unknown) {
  const where = query
  return where
}
""",
        "web/list.ts": """export function load() {
  const url = "/articles"
  return fetch("/articles")
}
""",
    }
    for name, text in sources.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, tuple(sorted(sources)), Event())
    found = snippets.build_units(outline, sources)
    spans = {c.name: (c.start_line, c.end_line) for c in found}
    assert spans["router.get /articles"] == (4, 7) and spans["router.post /articles"] == (9, 12)
    names = {c.id: c.name for c in found}
    joined = {(names[l.source], names[l.target]) for l in find_links(outline, sources, found)}
    assert ("router.get /articles", "listArticles") in joined
    assert ("load", "router.get /articles") in joined


def test_code_written_outside_functions_becomes_units(tmp_path):
    loop = "\n".join(f"    step_{n} = update(batch, {n})" for n in range(50))
    sources = {
        "train.py": f"""import torch

learning_rate = 6e-4
max_iters = 600000


def get_batch(split):
    data = load(split)
    picked = data[:8]
    return picked


model = build()
optimizer = configure(model, learning_rate)
state = restore(model)
scaler = make_scaler()
ready = warm_up(model)
best = 1e9

while True:
    batch = get_batch("train")
{loop}

    loss = model(batch)
    loss.backward()
    optimizer.step()
    if done(loss):
        break
log(best)
""",
    }
    (tmp_path / "train.py").write_text(sources["train.py"], encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, ("train.py",), Event())
    found = snippets.build_units(outline, sources)
    lines = sources["train.py"].split("\n")
    outside = [c for c in found if c.name.startswith("train.py ")]

    assert "get_batch" in {c.name for c in found}
    # 설정 두 줄은 너무 짧아 조각이 아니고, 함수 뒤의 본문은 조각이 된다
    assert all(c.start_line > 10 for c in outside)
    assert lines[outside[0].start_line - 1] == "model = build()"
    # 긴 본문은 빈 줄에서 나뉘고, 파일 끝까지 조각에 들어간다
    assert len(outside) == 2 and lines[outside[-1].end_line - 1] == "log(best)"
    assert "optimizer.step()" in "\n".join(lines[outside[-1].start_line - 1 : outside[-1].end_line])
    # 부르는 쪽으로 이어진다
    names = {c.id: c.name for c in found}
    assert any(names[l.target] == "get_batch" and names[l.source].startswith("train.py ")
               for l in find_links(outline, sources, found))
