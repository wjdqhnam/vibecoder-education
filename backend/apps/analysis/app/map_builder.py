"""지도 만들기: 계획 1회(기능과 시작점) → 기능마다 데이터 흐름 추적과 말할 설명 → 전체 구조와 소개.

LLM은 코드 조각 번호와 줄을 고르고 글을 쓴다. 코드 원문, id, 연결의 확인 여부는 코드가 정한다.
"""
import asyncio
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, TypeVar

from apps.analysis.app import map_prompts as prompts
from apps.analysis.app.llm_gateway import LlmGateway
from apps.analysis.domain import candidates as snippets
from apps.analysis.domain import languages
from apps.analysis.domain import map as rules
from apps.analysis.domain.candidates import Candidate
from apps.analysis.domain.errors import LlmFailed
from apps.analysis.domain.links import HTTP, Link, find_links, neighbourhood
from apps.analysis.domain.llm import Effort, LlmRequest
from apps.analysis.domain.outline import Outline, Symbol

logger = logging.getLogger(__name__)

TREE_CHARS = 30_000
CODE_CHARS = 100_000
README_CHARS = 4_000
LINKS_SHOWN = 200
TRACE_CHARS = 30_000  # 기능 하나를 추적할 때 보내는 코드
SUPPLEMENT_FILES = 5  # 파서가 없는 언어에서 심볼을 보완할 파일 수
SUPPLEMENT_BELOW = 8  # 코드 조각이 이보다 적을 때만 보완한다
_UNUSABLE = "AI가 지도를 만들지 못했습니다. 잠시 후 다시 시도해 주세요."
_KINDS = {"receive": "받음", "change": "처리", "send": "넘김"}

Parsed = TypeVar("Parsed")


@dataclass(frozen=True)
class _Feature:
    id: str
    name: str
    starts: tuple[str, ...]


class MapBuilder:
    def __init__(self, gateway: LlmGateway) -> None:
        self._gateway = gateway

    async def build(
        self, folder: Path, outline: Outline, name: str, on_step: Callable[[int], None] = lambda _: None
    ) -> tuple[rules.MapNode, tuple[rules.InterviewItem, ...]]:
        texts = {item.path: (folder / item.path).read_text(encoding="utf-8") for item in outline.files}
        outline = await self._supplement(outline, texts)
        found = snippets.build_units(outline, texts)
        if not found:
            raise LlmFailed("설명할 코드를 찾지 못했습니다. 소스 코드가 있는 저장소인지 확인해 주세요.")

        links = find_links(outline, texts, found)
        context = self._context(name, outline, texts, found, links)
        features = await self._plan(context, found)
        on_step(2)

        blueprint = asyncio.create_task(self._architecture(context))
        try:
            share = rules.question_share(len(features))
            traced = await asyncio.gather(*(self._feature(f, outline, found, links, texts, share) for f in features))
            built = [node for node, _ in (t for t in traced if t is not None)]
            items = [item for _, item in (t for t in traced if t is not None)]
            if not built:
                raise LlmFailed(_UNUSABLE)
            root, more = await self._root(name, texts, built, rules.INTERVIEW_ITEMS - len(items))
            root, interview = replace(root, architecture=await blueprint), (*items, *more)
            broken = rules.violations(root, interview)
            if broken:  # 우리가 만든 검사 문장과 노드 id뿐이다
                logger.error("map invalid: %s", "; ".join(broken[:5]))
                raise LlmFailed(_UNUSABLE)
            return root, interview
        finally:
            blueprint.cancel()  # 이미 끝났으면 아무 일도 없다

    # 호출과 재시도

    async def _ask(
        self, feature: str, system: str, prompt: str, schema: dict[str, Any], effort: Effort,
        parse: Callable[[dict[str, Any]], Parsed], again: Effort = "high",
    ) -> Parsed:
        """실패하면 이유를 붙여 한 번 더 부른다."""
        try:
            reply = await self._gateway.generate(LlmRequest(feature, system, prompt, schema, effort))
            return parse(reply.data)
        except (LlmFailed, ValueError, KeyError, TypeError) as error:
            reason = str(error) if isinstance(error, ValueError) else "결과 형식이 맞지 않음"
            # 사유는 우리가 만든 검사 문장이거나 빠진 필드 이름이다. 코드 내용은 남기지 않는다
            detail = str(error) if isinstance(error, (ValueError, KeyError)) else ""
            logger.info("llm retry feature=%s error=%s detail=%s", feature, type(error).__name__, detail)
            retry =f"{prompt}\n\n이전 결과는 쓸 수 없었다: {reason}. 규칙을 지켜 다시 만들어라."
            reply = await self._gateway.generate(LlmRequest(feature, system, retry, schema, again, retry=True))
            try:
                return parse(reply.data)
            except (ValueError, KeyError, TypeError) as second:
                raise LlmFailed(_UNUSABLE) from second

    # 파서가 없는 언어 보완

    async def _supplement(self, outline: Outline, texts: Mapping[str, str]) -> Outline:
        if len(snippets.build_units(outline, texts)) >= SUPPLEMENT_BELOW:
            return outline
        targets = [
            item for item in outline.files
            if snippets.showable(item) and not item.symbols and item.language not in ("css", "html")
            and rules.MAX_CODE_LINES < item.lines and item.chars <= CODE_CHARS // 4
        ][:SUPPLEMENT_FILES]

        async def symbols(path: str, count: int) -> tuple[str, tuple[Symbol, ...]]:
            lines = texts[path].split("\n")
            try:
                reply = await self._gateway.generate(LlmRequest(
                    "symbols", prompts.SYMBOL_SYSTEM, snippets.numbered(texts[path], 1, count),
                    prompts.SYMBOL_SCHEMA, "low",
                ))
                return path, tuple(
                    Symbol(s["name"], "function", s["start_line"], s["end_line"]) for s in reply.data["symbols"]
                    # 이름이 그 줄에 실제로 있는 것만 믿는다
                    if 1 <= s["start_line"] <= s["end_line"] <= len(lines)
                    and s["name"].split(".")[-1] in " ".join(lines[s["start_line"] - 1 : s["start_line"] + 1])
                )
            except (LlmFailed, KeyError, TypeError):  # 보완은 실패하면 건너뛴다
                return path, ()

        found = dict(await asyncio.gather(*(symbols(item.path, item.lines) for item in targets)))
        files = tuple(replace(item, symbols=found[item.path]) if found.get(item.path) else item for item in outline.files)
        return replace(outline, files=files)

    # 계획

    async def _plan(self, context: str, found: tuple[Candidate, ...]) -> tuple[_Feature, ...]:
        known = {c.id for c in found}

        def parse(data: dict[str, Any]) -> tuple[_Feature, ...]:
            features, used = [], set()
            for number, raw in enumerate(data["features"][: rules.MAX_FEATURES], 1):
                starts = tuple(dict.fromkeys(s for s in raw["starts"] if s in known))[:3]
                if starts:
                    feature_id = rules.node_id(raw["id"], f"feature-{number}", used)
                    features.append(_Feature(feature_id, raw["name"].strip() or feature_id, starts))
            if not features:
                raise ValueError("starts에 candidates의 번호를 고른 기능이 하나도 없음")
            return tuple(features)

        return await self._ask("map-plan", prompts.PLAN_SYSTEM, context, prompts.PLAN_SCHEMA, "high", parse)

    def _context(
        self, name: str, outline: Outline, texts: Mapping[str, str], found: tuple[Candidate, ...],
        links: tuple[Link, ...],
    ) -> str:
        """계획과 전체 구조를 만들 때 보내는 저장소 요약."""
        tree, size = [], 0
        for item in outline.files:
            routes = " ".join(f"{r.method} {r.path}" for r in item.routes[:8])
            tables = " ".join(t.name for t in item.tables[:8])
            uses = " ".join(item.references[:6])
            line = f"{item.path} ({item.language}, {item.lines}줄)"
            line += f" 라우트: {routes}" if routes else ""
            line += f" 테이블: {tables}" if tables else ""
            line += f" 사용: {uses}" if uses else ""
            if size + len(line) > TREE_CHARS:
                tree.append("… (이하 생략)")
                break
            tree.append(line)
            size += len(line) + 1

        bodies, size = [], 0
        for path in outline.selected:
            body = f"<file path=\"{path}\">\n{texts[path]}\n</file>"
            if size + len(body) > CODE_CHARS:
                continue
            bodies.append(body)
            size += len(body)

        listing = "\n".join(f"{c.id} {c.path}:{c.start_line}-{c.end_line} {c.name}" for c in found)
        # 화면에서 서버로 가는 연결을 먼저 담는다
        wiring = "\n".join(
            f"{l.source} → {l.target} ({l.kind})"
            for l in sorted(links, key=lambda l: l.kind != HTTP)[:LINKS_SHOWN]
        )
        return (
            f"저장소 이름: {name}\n\n## 파일 목록 (중요한 순서)\n" + "\n".join(tree)
            + f"\n\n## candidates\n{listing}\n\n## 연결\n{wiring}\n\n## 주요 파일 내용\n" + "\n".join(bodies)
        )

    # 데이터 흐름

    async def _feature(
        self, feature: _Feature, outline: Outline, found: tuple[Candidate, ...], links: tuple[Link, ...],
        texts: Mapping[str, str], share: int,
    ) -> tuple[rules.MapNode, rules.InterviewItem] | None:
        bundle = neighbourhood(feature.starts, outline, found, links, texts, TRACE_CHARS)
        inside = {c.id for c in bundle}
        wiring = "\n".join(
            f"{l.source} → {l.target} ({l.kind})" for l in links if l.source in inside and l.target in inside
        )
        code = "\n\n".join(
            f"### {c.id} {c.path} ({c.name})\n{snippets.numbered(texts[c.path], c.start_line, c.end_line)}" for c in bundle
        )
        prompt = (
            f"기능 이름: {feature.name}\n데이터가 들어오는 조각: {', '.join(feature.starts)}\n\n"
            f"## 코드에서 확인한 호출 (부르는 쪽 → 불리는 쪽)\n{wiring}\n\n## 코드 조각\n{code}"
        )
        try:
            # 실측: low 40~73초, medium 56~149초, high는 150초 제한을 자주 넘김. 재시도만 medium으로 올린다
            children, segments, edges = await self._ask(
                "trace", prompts.TRACE_SYSTEM, prompt, prompts.TRACE_SCHEMA, "low",
                lambda data: _flow(data, bundle, links, texts), again="medium",
            )
            described = "\n".join(
                f"- {c.name}: {c.summary}" + (f" (갈림길: {'; '.join(c.io.branches)})" if c.io.branches else "")
                for c in children
            )
            about = f"기능 이름: {feature.name}\n\n## 코드에서 확인한 단계\n{described}"
            # 설명과 질문은 같은 단계 목록만 보므로 함께 부른다
            talk, (questions, items), proven = await asyncio.gather(
                self._talk("explain", prompts.FEATURE_SYSTEM, about),
                self._questions(feature.id, (feature.id,), about, share, 1, ()),
                self._verify(children, "\n".join(texts[path] for path in {c.path for c in bundle})),
            )
            children = tuple(
                replace(c, evidence=(_evidence(c),), inferred=False) if c.id in proven else c for c in children
            )
            # 기능의 설명과 질문은 단계 설명으로만 만들었다. 단계가 대부분 확인됐을 때만 확인된 것으로 본다
            if len(proven) >= rules.PROVEN_SHARE * len(children):
                grounds = tuple(dict.fromkeys(_evidence(c) for c in children if c.id in proven))
                questions = tuple(replace(q, evidence=grounds, inferred=False) for q in questions)
        except LlmFailed as error:  # 한 기능이 실패해도 나머지 지도는 만든다
            logger.warning("feature failed: %s", error)  # 우리가 만든 안내 문장이라 코드가 섞이지 않는다
            return None
        return rules.MapNode(
            id=feature.id, name=feature.name, tech=talk["tech"], summary=talk["summary"],
            pitch=rules.spoken(talk["definition"], talk["flow"], talk["caution"]), pos=rules.Position(50, 50),
            why=rules.Why(**talk["why"]), children=children, edges=edges, segments=segments, flow=True,
            questions=questions, evidence=questions[0].evidence, inferred=questions[0].inferred,
        ), items[0]

    async def _verify(self, steps: tuple[rules.MapNode, ...], corpus: str) -> set[str]:
        """근거가 확인된 단계의 id. 설명에 나온 이름이 코드에 있고(코드로 검사), 인용한 코드가 설명을 뒷받침해야 한다."""
        named = [
            step for step in steps
            if all(name.removesuffix("()") in corpus for name in rules.code_names(step.summary))
        ]
        if not named:
            return set()
        prompt = "\n\n".join(
            f"### {step.id}\n설명: {step.summary}\n코드 ({step.code.path}):\n"
            + snippets.numbered(step.code.source, 1, rules.MAX_CODE_LINES)
            for step in named if step.code
        )
        try:
            reply = await self._gateway.generate(
                LlmRequest("verify", prompts.VERIFY_SYSTEM, prompt, prompts.VERIFY_SCHEMA, "low")
            )
            judged = {r["id"]: r["supported"] is True for r in reply.data["results"]}
        except (LlmFailed, KeyError, TypeError):  # 판정하지 못하면 모두 추정으로 둔다
            logger.warning("verify failed")
            return set()
        return {step.id for step in named if judged.get(step.id)}

    async def _questions(
        self, node: str, path: tuple[str, ...], about: str, count: int, picks: int, made: tuple[str, ...]
    ) -> tuple[tuple[rules.Question, ...], tuple[rules.InterviewItem, ...]]:
        """질문 count개와, 그중 처음 picks개의 면접 항목."""
        taken = {rules.same_question(q) for q in made}

        def parse(data: dict[str, Any]) -> tuple[tuple[rules.Question, ...], tuple[rules.InterviewItem, ...]]:
            questions: list[rules.Question] = []
            items: list[rules.InterviewItem] = []
            seen = set(taken)
            for raw in data["questions"]:
                texts = [raw["q"].strip(), raw["weak"].strip(), raw["strong"].strip()]
                same = rules.same_question(texts[0])
                if not all(texts) or same in seen or len(questions) == count:
                    continue
                seen.add(same)
                question = rules.Question(f"{node}-q{len(questions) + 1}", *texts, raw["followUp"].strip() or None)
                questions.append(question)
                points = tuple(
                    rules.Point(p["label"].strip(), p["why"].strip(), p["follow"].strip(), rules.keywords(p["keywords"]))
                    for p in raw["points"]
                )
                points = tuple(p for p in points if p.label and p.why and p.follow and p.keywords)[:3]
                if len(items) < picks and len(points) >= 2:
                    items.append(rules.InterviewItem(question.id, path, points))
            if len(questions) < count:
                raise ValueError(f"서로 다른 질문이 {count}개보다 적음")
            if len(items) < picks:
                raise ValueError(f"points가 2~3개인 질문이 {picks}개보다 적음")
            return tuple(questions), tuple(items)

        listed = "\n".join(f"- {q}" for q in made) or "(없음)"
        prompt = (
            f"질문 수: {count}\npoints를 채울 질문: 처음 {picks}개\n\n{about}\n\n## 이미 만든 질문\n{listed}"
        )
        return await self._ask(
            "questions", prompts.QUESTION_SYSTEM, prompt, prompts.QUESTION_SCHEMA, "medium", parse, again="medium"
        )

    async def _talk(self, feature: str, system: str, prompt: str) -> dict[str, Any]:
        """말로 하는 설명. 코드 이름이 섞이면 한 번 다시 만든다."""
        attempts = 0

        def parse(data: dict[str, Any]) -> dict[str, Any]:
            nonlocal attempts
            attempts += 1
            rules.Why(**data["why"])
            if not data["flow"]:
                raise ValueError("flow가 비어 있음")
            mixed = rules.code_names(" ".join([data["definition"], *data["flow"]]))
            if mixed and attempts == 1:  # 두 번째는 받아들인다
                raise ValueError(f"말하는 설명에 코드 이름을 쓰지 않는다: {', '.join(mixed[:5])}")
            return data

        return await self._ask(feature, system, prompt, prompts.TALK_SCHEMA, "medium", parse, again="medium")

    async def _architecture(self, context: str) -> rules.Architecture | None:
        def parse(data: dict[str, Any]) -> rules.Architecture:
            return rules.architecture(
                [rules.Part(p["id"], p["layer"], p["name"], p["tech"], p["summary"]) for p in data["parts"]],
                [rules.Link(l["from"], l["to"], l["label"]) for l in data["links"]],
            )

        try:
            return await self._ask(
                "architecture", prompts.ARCHITECTURE_SYSTEM, context, prompts.ARCHITECTURE_SCHEMA, "medium", parse
            )
        except LlmFailed:  # 전체 구조 그림이 없어도 기능 흐름은 보여 준다
            logger.warning("architecture failed")
            return None

    async def _root(
        self, name: str, texts: Mapping[str, str], features: list[rules.MapNode], picks: int
    ) -> tuple[rules.MapNode, tuple[rules.InterviewItem, ...]]:
        features = [replace(feature, pos=pos) for feature, pos in zip(features, rules.grid(len(features)))]
        readme = sorted(
            (p for p in texts if languages.is_readme(PurePosixPath(p))), key=lambda p: (p.count("/"), p)
        )
        prompt = (
            f"저장소 이름: {name}\n\n## README 앞부분\n{texts[readme[0]][:README_CHARS] if readme else '(없음)'}\n\n"
            + "\n\n".join(f"## {f.name}\n기술: {f.tech}\n{f.summary}\n{f.pitch}" for f in features)
        )
        made = tuple(q.q for f in features for q in f.questions)
        about = "프로젝트 전체에 대한 질문을 만든다. 기능 하나가 아니라 구조, 기술 선택, 기능 사이의 관계를 묻는다.\n\n" + "\n\n".join(
            f"## {f.name}\n기술: {f.tech}\n{f.summary}\n약점: {f.why.limit if f.why else ''}" for f in features
        )
        talk, (questions, items) = await asyncio.gather(
            self._talk("intro", prompts.ROOT_SYSTEM, prompt),
            self._questions("root", (), about, rules.MAX_QUESTIONS - len(made), picks, made),
        )
        # 소개와 전체 질문은 기능 설명으로 만들었다. 기능이 대부분 확인됐을 때만 확인된 것으로 본다
        proven = tuple(f.evidence[0] for f in features if f.evidence and not f.inferred)
        grounds = proven if len(proven) >= rules.PROVEN_SHARE * len(features) else ()
        questions = tuple(replace(q, evidence=grounds, inferred=False) for q in questions) if grounds else questions
        return rules.MapNode(
            id="root", name=name, tech=talk["tech"], summary=talk["summary"],
            pitch=rules.spoken(talk["definition"], talk["flow"], talk["caution"]) + f"\n\n{rules.INTRO_BLANK}",
            pos=rules.Position(50, 50), why=rules.Why(**talk["why"]), children=tuple(features), questions=questions,
            evidence=grounds or None, inferred=not grounds,
        ), items


def _evidence(step: rules.MapNode) -> rules.Evidence:
    assert step.code is not None  # 단계는 항상 코드를 가진다
    code = step.code
    return rules.Evidence(code.path, code.start_line, code.start_line + code.source.count("\n"))


def _flow(
    data: dict[str, Any], bundle: tuple[Candidate, ...], links: tuple[Link, ...], texts: Mapping[str, str]
) -> tuple[tuple[rules.MapNode, ...], tuple[rules.Segment, ...], tuple[rules.Edge, ...]]:
    """추적 결과를 단계, 구간, 연결로 바꾼다. 보낸 조각과 그 안의 줄만 받아들인다."""
    names = {c.id: c.name for c in bundle}
    by_id = {c.id: c for c in bundle}

    def readable(text: str) -> str:  # 설명에 남은 조각 번호는 함수 이름으로
        return re.sub(r"(?<![A-Za-z0-9_])u\d+(?![A-Za-z0-9_])", lambda m: names.get(m.group(0), m.group(0)), text)

    steps: list[tuple[rules.MapNode, str, bool]] = []  # 노드, 조각 번호, 실패 길
    segments: list[rules.Segment] = []
    used: set[str] = set()
    # 실패 길은 성공 길 뒤에 둔다
    unknown = without_lines = 0  # 버린 단계: 보내지 않은 조각, 맞는 줄이 없는 조각
    for segment in sorted(data["segments"], key=lambda g: bool(g["failure"])):
        ids = []
        for raw in segment["steps"]:
            # 'u12 login' 처럼 번호에 다른 말을 붙여도 번호만 읽는다
            number = re.search(r"u\d+", raw["unit"])
            unit = by_id.get(number.group(0)) if number else None
            if unit is None:
                unknown += 1
                continue
            failed = bool(segment["failure"])
            if sum(f == failed for _, _, f in steps) >= (rules.HARD_FAILURE_STEPS if failed else rules.HARD_STEPS):
                continue
            notes = [
                rules.Note(
                    n["from"], n["to"], f"{_KINDS.get(n['kind'], '처리')}: {readable(n['title'])}", readable(n["body"])
                )
                for n in raw["lines"]
            ]
            first, last = rules.shown_range(unit.start_line, unit.end_line, notes)
            notes = rules.clean_notes(notes, first, last)
            if not notes:
                without_lines += 1
                continue
            node_id = rules.node_id(f"s{len(steps) + 1}", "step", used)
            does = readable(raw["does"])
            node = rules.MapNode(
                id=node_id, name=readable(raw["name"]), tech=unit.path.rsplit("/", 1)[-1], summary=does, pitch=does,
                pos=rules.Position(50, 50),
                code=rules.CodeBlock(unit.path, first, snippets.excerpt(texts[unit.path], first, last), notes),
                io=rules.Io(
                    readable(raw["receives"]), readable(raw["passes"]),
                    tuple(readable(b) for b in raw["branches"]),
                ),
            )
            steps.append((node, unit.id, bool(segment["failure"])))
            ids.append(node_id)
        if ids:
            segments.append(rules.Segment(
                readable(segment["from"]), readable(segment["to"]), tuple(ids), bool(segment["failure"])
            ))
    if not steps:
        raise ValueError(
            "보낸 코드 조각의 번호와 그 안의 줄 번호를 쓴 단계가 없음 "
            f"(없는 조각 번호 {unknown}개, 줄 번호가 조각 밖인 단계 {without_lines}개)"
        )
    children = tuple(replace(node, pos=pos) for (node, _, _), pos in zip(steps, rules.grid(len(steps))))
    # 확인한 연결: 같은 조각, 부르는 방향, 부른 곳으로 돌아오는 방향. 성공 길과 실패 길은 잇지 않는다
    joined = {(l.source, l.target) for l in links}
    edges = tuple(
        rules.Edge(a.id, b.id, a.io.passes, guessed=not (x == y or (x, y) in joined or (y, x) in joined))
        for (a, x, failed_a), (b, y, failed_b) in zip(steps, steps[1:])
        if failed_a == failed_b
    )
    return children, tuple(segments), edges
