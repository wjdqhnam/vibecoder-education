import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ConfigDict

from apps.rag.app.ask_service import AskService
from apps.rag.dependencies import get_ask_service
from apps.rag.domain import answer as rules
from core import consent, metrics
from core.auth import CurrentUser, get_current_user
from core.schema import ApiModel

# 형식은 docs/specs/api.md
router = APIRouter(prefix="/api/ask", tags=["rag"])

_STATUS = {rules.TooLarge: 413, rules.RateLimited: 429, rules.AnswerFailed: 502}


class NoteSchema(ApiModel):
    title: str
    body: str


class SourceSchema(ApiModel):
    path: str
    start_line: int
    source: str


class CandidateSchema(ApiModel):
    question_id: str
    q: str


class AskRequest(ApiModel):
    question: str
    path: list[str]
    note: NoteSchema | None = None
    sources: list[SourceSchema]
    allow_guess: bool = False
    candidates: list[CandidateSchema] = []  # 임베딩을 쓰지 않는 동안은 읽지 않는다
    store: bool = False  # 이 프로젝트의 질문과 답변을 보관해도 된다고 사용자가 골랐는지


class _Out(ApiModel):
    model_config = ConfigDict(from_attributes=True)


class EvidenceSchema(_Out):
    path: str
    start_line: int
    end_line: int


class StepSchema(_Out):
    say: str
    path: list[str]
    lines: tuple[int, int] | None = None
    evidence: list[EvidenceSchema] | None = None


class AnswerSchema(_Out):
    title: str
    steps: list[StepSchema]
    your_turn: str | None = None


class AskResponse(_Out):
    status: str
    answer: AnswerSchema | None
    matched_question_id: str | None


@router.post("", response_model=None)
async def ask(
    body: AskRequest, request: Request, service: Annotated[AskService, Depends(get_ask_service)],
    user: Annotated[CurrentUser | None, Depends(get_current_user)],
) -> dict[str, Any]:
    started = time.monotonic()
    try:
        reply = await service.ask(
            body.question, body.path, (body.note.title, body.note.body) if body.note else None,
            [rules.Source(s.path, s.start_line, s.source) for s in body.sources], body.allow_guess,
            client=request.client.host if request.client else "unknown",
        )
    except rules.AskError as error:
        metrics.record("ask", status="error", reason=type(error).__name__)
        raise HTTPException(status_code=_STATUS[type(error)], detail=str(error))
    metrics.record(
        "ask", status=reply.status, topic=reply.topic, guess=body.allow_guess,
        ms=int((time.monotonic() - started) * 1000),
    )
    if reply.answer:  # 선택 동의를 한 사용자만. 코드와 경로는 넣지 않는다
        consent.keep(
            user.id if user else None, body.store, "ask", question=body.question,
            answer=" ".join(step.say for step in reply.answer.steps), status=reply.status,
        )
    data = AskResponse.model_validate(reply).model_dump(by_alias=True)
    if data["answer"]:  # 답변 안의 빈 항목(lines, evidence, yourTurn)은 뺀다
        data["answer"] = AnswerSchema.model_validate(reply.answer).model_dump(by_alias=True, exclude_none=True)
    return data
