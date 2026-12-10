"""지도 만들기. LLM은 정해 둔 답을 돌려주는 대체 구현을 쓴다."""
import asyncio
import re
import zipfile
from dataclasses import replace
from threading import Event

import pytest

from apps.analysis.adapter.inbound.schemas import AnalysisSchema, MapNodeSchema
from apps.analysis.adapter.outbound.temp_workspace import TempWorkspace
from apps.analysis.adapter.outbound.tree_sitter_parser import TreeSitterParser
from apps.analysis.adapter.outbound.zip_extractor import ZipExtractor
from apps.analysis.app.job_service import JobService
from apps.analysis.app.llm_gateway import LlmGateway
from apps.analysis.app.map_builder import MapBuilder
from apps.analysis.app.outline_builder import OutlineBuilder
from apps.analysis.app.ports.output import LlmClient
from apps.analysis.domain import map as rules
from apps.analysis.domain.errors import LlmFailed
from apps.analysis.domain.limits import Limits
from apps.analysis.domain.llm import LlmReply

WHY = {"choice": "선택", "alternative": "대안", "limit": "한계"}


def function(name: str, lines: int) -> str:
    return f"def {name}():\n" + "".join(f"    step{i} = {i}\n" for i in range(lines - 2)) + "    return 1\n"


SOURCES = {
    "app/main.py": "from app.service import join\n\n\n" + function("main", 10),
    "app/service.py": function("join", 12),
    "app/long.py": function("huge", 120),
    "tests/test_main.py": function("test_main", 10),
}


def listed(prompt: str) -> dict[str, str]:
    """계획 지시문의 candidates 목록: 함수 이름 -> 번호"""
    return {name: cid for cid, name in re.findall(r"^(u\d+) [^:\n]+:\d+-\d+ (\w+)$", prompt, re.M)}


def bundled(prompt: str) -> dict[str, tuple[str, int, int]]:
    """추적 지시문의 코드 조각: 함수 이름 -> (번호, 첫 줄, 마지막 줄)"""
    found = {}
    for block in prompt.split("### ")[1:]:
        header, *lines = block.strip().split("\n")
        cid, name = header.split(" ")[0], header.rsplit("(", 1)[1].rstrip(")")
        numbers = [int(line.split("|")[0]) for line in lines if "|" in line]
        found[name] = (cid, numbers[0], numbers[-1])
    return found


def step(units, name, label=None, first=None, branches=()):
    cid, start, end = units.get(name, (name, 1, 2))
    line = start if first is None else first
    return {"unit": cid, "name": label or name, "receives": f"{cid}에서 받음", "does": f"{cid}가 처리한다",
            "passes": f"{name} 결과", "branches": list(branches),
            "lines": [{"from": line, "to": line + 1, "title": "t", "body": "b", "kind": "change"}]}


def trace_answer(prompt: str) -> dict:
    units = bundled(prompt)
    return {"segments": [
        {"from": "실패", "to": "화면", "failure": True, "steps": [step(units, "join", "오류", branches=["가득 차면 거절"])]},
        {"from": "입력", "to": "저장", "failure": False,
         "steps": [step(units, "main", "시작"), step(units, "join", "참여"), step(units, "u999"),
                   step(units, "join", "범위 밖", first=900)]},
    ]}


TALK = {"tech": "Python", "summary": "s", "definition": "모임에 참여하는 흐름입니다.", "flow": ["값을 받습니다.", "저장합니다."],
        "why": WHY, "caution": "저장 전에 확인합니다."}
ARCHITECTURE = {
    "parts": [{"id": "db", "layer": 9, "name": "DB", "tech": "t", "summary": "s"},
              {"id": "api", "layer": 2, "name": "서버", "tech": "t", "summary": "s"}],
    "links": [{"from": "api", "to": "db", "label": "SQL"}, {"from": "api", "to": "ghost", "label": "없음"}],
}


def question_answer(prompt):
    """달라는 수만큼 만들고, 같은 질문과 빈 질문을 하나씩 끼운다."""
    count = int(re.search(r"질문 수: (\d+)", prompt).group(1))
    kind = "전체" if "프로젝트 전체" in prompt else "기능"
    point = {"label": "핵심", "why": "이유", "follow": "꼬리", "keywords": ["Row Lock", "잠금", " "]}
    made = [
        {"q": f"{kind} 질문 {n}?", "weak": "얕은 답", "strong": "좋은 답", "followUp": "" if n == 1 else "이어서?",
         "points": [point, {**point, "label": "둘째"}, {**point, "keywords": []}]}
        for n in range(1, count + 1)
    ]
    return {"questions": [made[0], {**made[0], "q": f"{kind}  질문 1"}, {**made[0], "q": " "}, *made[1:]]}


class FakeLlm(LlmClient):
    def __init__(self, trace=trace_answer, talk=TALK, architecture=ARCHITECTURE, questions=question_answer):
        self.requests, self.trace, self.talk, self.architecture = [], trace, talk, architecture
        self.questions = questions
        self.rejected: set[str] = set()  # 근거 판정에서 거부할 단계

    async def generate(self, request):
        self.requests.append(request)
        if request.feature == "map-plan":
            names = listed(request.prompt)
            data = {"features": [{"id": "Join Group!", "name": "모임 참여", "starts": [names["main"], "u999"]},
                                 {"id": "none", "name": "없음", "starts": ["u999"]}]}
        elif request.feature == "trace":
            data = self.trace(request.prompt)
        elif request.feature == "architecture":
            data = self.architecture
        elif request.feature == "questions":
            data = self.questions(request.prompt)
        elif request.feature == "verify":
            ids = re.findall(r"^### (\S+)$", request.prompt, re.M)
            data = {"results": [{"id": i, "supported": i not in self.rejected} for i in ids]}
        else:
            data = self.talk
        return LlmReply(data=data, input_tokens=10, output_tokens=5)


def build(tmp_path, client, sources=SOURCES):
    for name, text in sources.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, tuple(sorted(sources)), Event())
    builder = MapBuilder(LlmGateway(client, 200_000, 4, 10))
    return asyncio.run(builder.build(tmp_path, outline, "demo"))[0]


def test_fifteen_questions_and_six_interview_items(tmp_path):
    client = FakeLlm()
    for name, text in SOURCES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, tuple(sorted(SOURCES)), Event())
    root, interview = asyncio.run(MapBuilder(LlmGateway(client, 200_000, 4, 10)).build(tmp_path, outline, "demo"))
    data = MapNodeSchema.dump(root)
    [feature] = data["children"]

    # 기능이 하나면 기능에 6개, 전체에 9개. 단계에는 없다
    assert [q["id"] for q in feature["questions"]] == [f"join-group-q{n}" for n in range(1, 7)]
    assert [q["id"] for q in data["questions"]] == [f"root-q{n}" for n in range(1, 10)]
    assert all(leaf["questions"] == [] for leaf in feature["children"])
    assert [q["q"] for q in feature["questions"]][:2] == ["기능 질문 1?", "기능 질문 2?"]  # 같은 질문과 빈 질문은 버린다
    assert "followUp" not in feature["questions"][0] and feature["questions"][1]["followUp"] == "이어서?"
    # 전체 질문을 만들 때 기능의 질문을 알려 준다
    asked = [r.prompt for r in client.requests if r.feature == "questions"]
    assert any("- 기능 질문 3?" in prompt and "질문 수: 9" in prompt for prompt in asked)

    assert [(i.question_id, i.path) for i in interview] == [
        ("join-group-q1", ("join-group",)), *[(f"root-q{n}", ()) for n in range(1, 6)],
    ]
    # 낱말이 없는 핵심은 버리고, 낱말은 소문자에 공백 없이
    assert [(p.label, p.keywords) for p in interview[0].points] == [("핵심", ("rowlock", "잠금")), ("둘째", ("rowlock", "잠금"))]


def built(tmp_path, client):
    for name, text in SOURCES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    outline = OutlineBuilder(TreeSitterParser()).build(tmp_path, tuple(sorted(SOURCES)), Event())
    return asyncio.run(MapBuilder(LlmGateway(client, 200_000, 4, 10)).build(tmp_path, outline, "demo"))


def test_supported_explanations_get_evidence_and_lose_the_guess_mark(tmp_path):
    root, _ = built(tmp_path, FakeLlm())
    data = MapNodeSchema.dump(root)
    [feature] = data["children"]
    for node in (data, feature, *feature["children"], *data["questions"], *feature["questions"]):
        assert node["inferred"] is False and node["evidence"]
    step = feature["children"][0]
    lines = step["code"]["source"].count("\n")
    assert step["evidence"] == [
        {"path": step["code"]["path"], "startLine": step["code"]["startLine"],
         "endLine": step["code"]["startLine"] + lines}
    ]


def test_one_rejected_step_leaves_the_feature_and_its_questions_as_guesses(tmp_path):
    client = FakeLlm()
    client.rejected = {"s2"}
    root, _ = built(tmp_path, client)
    data = MapNodeSchema.dump(root)
    [feature] = data["children"]
    assert [(c["inferred"], "evidence" in c) for c in feature["children"]] == [(False, True), (True, False), (False, True)]
    for node in (data, feature, *data["questions"], *feature["questions"]):
        assert node["inferred"] is True and "evidence" not in node
    assert rules.violations(root, _) == []


def test_explanation_naming_code_that_does_not_exist_is_not_sent_for_judging(tmp_path):
    def invented(prompt):
        answer = trace_answer(prompt)
        for segment in answer["segments"]:
            for raw in segment["steps"]:
                raw["does"] = "ghost_function()을 부른다."
        return answer

    client = FakeLlm(trace=invented)
    root, _ = built(tmp_path, client)
    assert not [r for r in client.requests if r.feature == "verify"]
    assert all(step.inferred and step.evidence is None for step in root.children[0].children)


def broken_maps(root, interview):
    feature = root.children[0]
    step = feature.children[0]
    question = feature.questions[0]

    def with_feature(**changes):
        return replace(root, children=(replace(feature, **changes),))

    def with_step(**changes):
        return with_feature(children=(replace(step, **changes), *feature.children[1:]))

    note = step.code.notes[0]
    yield "1", replace(root, id="top"), interview
    yield "2", with_feature(segments=feature.segments[::-1]), interview
    yield "3", with_feature(questions=(replace(question, id=root.questions[0].id), *feature.questions[1:])), interview
    yield "4", with_step(io=None), interview
    yield "4", replace(root, children=()), interview
    yield "5", with_step(code=replace(step.code, notes=(note, note))), interview
    yield "6", with_feature(questions=feature.questions[1:]), interview
    yield "6", with_step(questions=(question,)), interview
    yield "7", with_feature(edges=(rules.Edge("s1", "ghost", "x"),)), interview
    yield "8", with_step(pos=rules.Position(5, 50)), interview
    yield "9", with_step(evidence=None, inferred=False), interview
    yield "면접", root, interview[:5]
    yield "면접", root, (replace(interview[0], path=()), *interview[1:])
    yield "면접", root, (replace(interview[0], points=interview[0].points[:1]), *interview[1:])
    point = replace(interview[0].points[0], keywords=("Row Lock",))
    yield "면접", root, (replace(interview[0], points=(point, point)), *interview[1:])


def test_every_broken_condition_is_reported(tmp_path):
    root, interview = built(tmp_path, FakeLlm())
    assert rules.violations(root, interview) == []
    for number, bad_root, bad_interview in broken_maps(root, interview):
        found = rules.violations(bad_root, bad_interview)
        assert any(message.startswith(number) for message in found), number


def test_too_few_questions_are_asked_again_once_then_the_feature_is_dropped(tmp_path):
    client = FakeLlm(questions=lambda prompt: {"questions": []})
    with pytest.raises(LlmFailed):
        build(tmp_path, client)
    assert len([r for r in client.requests if r.feature == "questions"]) == 2


def test_map_follows_the_api_conditions(tmp_path):
    client = FakeLlm()
    data = MapNodeSchema.dump(build(tmp_path, client))

    assert data["id"] == "root" and data["name"] == "demo" and data["pitch"].endswith(rules.INTRO_BLANK)
    [feature] = data["children"]
    assert (feature["id"], feature["flow"]) == ("join-group", True)
    assert feature["pitch"] == "모임에 참여하는 흐름입니다.\n\n1. 값을 받습니다.\n2. 저장합니다.\n\n헷갈리기 쉬운 점: 저장 전에 확인합니다."
    # 없는 조각과 조각 밖의 줄은 버리고, 실패 길은 성공 길 뒤에 둔다
    assert [c["name"] for c in feature["children"]] == ["시작", "참여", "오류"]
    assert [(g["from"], g["failure"], g["steps"]) for g in feature["segments"]] == [
        ("입력", False, ["s1", "s2"]), ("실패", True, ["s3"]),
    ]
    # main은 join의 모듈을 가져오지만 부르지 않아 추정이다. 성공 길과 실패 길 사이에는 연결이 없다
    assert [(e["from"], e["to"], e["guessed"]) for e in feature["edges"]] == [("s1", "s2", True)]
    assert feature["children"][2]["io"]["branches"] == ["가득 차면 거절"]
    assert feature["children"][0]["io"]["receives"] == "main에서 받음"  # 조각 번호는 함수 이름으로
    for leaf in feature["children"]:
        code = leaf["code"]
        shown = code["source"].split("\n")
        original = (tmp_path / code["path"]).read_text(encoding="utf-8").split("\n")
        assert shown == original[code["startLine"] - 1 : code["startLine"] - 1 + len(shown)]
        assert len(shown) <= 80
        last = code["startLine"] + len(shown) - 1
        assert all(code["startLine"] <= n["from"] <= n["to"] <= last for n in code["notes"])
        assert "children" not in leaf and "flow" not in leaf
    assert [p["layer"] for p in data["architecture"]["parts"]] == [2, 3]
    assert data["architecture"]["links"] == [{"from": "api", "to": "db", "label": "SQL"}]
    assert data["inferred"] is False
    assert not any("test_main" in r.prompt for r in client.requests if r.feature == "trace")


def test_spoken_explanation_with_code_names_is_asked_again_once(tmp_path):
    client = FakeLlm(talk={**TALK, "flow": ["join_group()을 부릅니다."]})
    data = MapNodeSchema.dump(build(tmp_path, client))
    asked = [r for r in client.requests if r.feature == "explain"]
    assert len(asked) == 2 and "코드 이름" in asked[1].prompt
    assert data["children"]  # 두 번째 결과는 받아들인다


def test_fails_when_no_flow_can_be_traced_and_never_uses_high_effort(tmp_path):
    client = FakeLlm(trace=lambda prompt: {"segments": []})
    with pytest.raises(LlmFailed):
        build(tmp_path, client)
    assert [r.effort for r in client.requests if r.feature == "trace"] == ["low", "medium"]


def test_map_is_built_without_the_architecture_picture(tmp_path):
    data = MapNodeSchema.dump(build(tmp_path, FakeLlm(architecture={"parts": [], "links": []})))
    assert "architecture" not in data and data["children"]


def test_repository_without_code_fails_without_calling_the_model(tmp_path):
    client = FakeLlm()
    with pytest.raises(LlmFailed):
        build(tmp_path, client, {"README.md": "# 문서만\n"})
    assert client.requests == []


def test_symbols_of_a_language_without_parser_come_from_the_model_and_are_checked(tmp_path):
    code = "proc join() =\n" + "".join(f"  echo {i}\n" for i in range(10)) + "".join("# 여백\n" for _ in range(120))

    class Supplement(FakeLlm):
        async def generate(self, request):
            if request.feature == "symbols":
                self.requests.append(request)
                found = [{"name": "join", "start_line": 1, "end_line": 11},
                         {"name": "invented", "start_line": 20, "end_line": 30}]
                return LlmReply(data={"symbols": found}, input_tokens=1, output_tokens=1)
            if request.feature == "map-plan":
                self.requests.append(request)
                names = listed(request.prompt)
                assert set(names) == {"join"}  # 이름이 그 줄에 없는 것은 버린다
                feature = {"id": "join", "name": "참여", "starts": [names["join"]]}
                return LlmReply(data={"features": [feature]}, input_tokens=1, output_tokens=1)
            if request.feature == "trace":
                self.requests.append(request)
                segment = {"from": "a", "to": "b", "failure": False, "steps": [step(bundled(request.prompt), "join")]}
                return LlmReply(data={"segments": [segment]}, input_tokens=1, output_tokens=1)
            return await super().generate(request)

    client = Supplement()
    data = MapNodeSchema.dump(build(tmp_path, client, {"src/group.nim": code}))
    assert data["children"][0]["children"][0]["code"]["source"].startswith("proc join() =")
    assert [r.effort for r in client.requests if r.feature == "symbols"] == ["low"]


def test_upload_job_ends_done_with_the_analysis(tmp_path):
    async def scenario():
        workspace = TempWorkspace(tmp_path / "jobs")
        service = JobService(
            None, ZipExtractor(Limits()), OutlineBuilder(TreeSitterParser()), workspace, Limits(),
            mapper=MapBuilder(LlmGateway(FakeLlm(), 200_000, 4, 10)),
        )
        job_id, archive = service.reserve_upload()
        with zipfile.ZipFile(archive, "w") as file:
            for name, text in SOURCES.items():
                file.writestr(name, text)
        job = await service.submit_upload(job_id, "demo.zip")
        while job.status in ("queued", "running"):
            await asyncio.sleep(0.01)
        return job, workspace.job_ids()

    job, folders = asyncio.run(scenario())
    assert (job.status, job.step, job.error, folders) == ("done", 2, None, [])
    data = AnalysisSchema.dump(job.result)
    assert data["source"] == {"type": "zip", "name": "demo.zip", "url": None, "private": True}
    assert data["map"]["name"] == "demo" and len(data["interview"]) == 6 and "createdAt" in data
    assert data["interview"][0]["questionId"] == "join-group-q1" and len(data["interview"][0]["points"]) == 2


@pytest.mark.parametrize("start, end, noted, expected", [
    (1, 60, 30, (1, 60)), (1, 200, 100, (97, 176)), (1, 200, 2, (1, 80)), (1, 100, 99, (96, 100)),
])
def test_long_code_is_cut_to_eighty_lines(start, end, noted, expected):
    assert rules.shown_range(start, end, [rules.Note(noted, noted, "t", "b")]) == expected


def test_code_names_are_found_in_spoken_text():
    assert rules.code_names("useAuth.ts의 loginMutation이 access_token을 login()에 넘깁니다") != ()
    assert rules.code_names("DB에서 계정을 찾고 JWT 토큰을 만들어 PostgreSQL에 저장합니다.") == ()


def test_overlapping_notes_are_dropped():
    notes = [rules.Note(1, 3, "a", "b"), rules.Note(3, 4, "c", "d"), rules.Note(5, 6, "e", "f")]
    assert [(n.start, n.end) for n in rules.clean_notes(notes, 1, 10)] == [(1, 3), (5, 6)]
