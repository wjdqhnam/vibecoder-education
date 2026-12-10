import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ConfigDict

from apps.interview.app.evaluate_service import EvaluateService
from apps.interview.dependencies import get_evaluate_service
from apps.interview.domain import evaluation as rules
from core import consent, metrics
from core.auth import CurrentUser, get_current_user
from core.schema import ApiModel

# 형식은 docs/specs/api.md
router = APIRouter(prefix="/api/interview", tags=["interview"])

_STATUS = {rules.TooLarge: 413, rules.RateLimited: 429, rules.JudgeFailed: 502}


class PointSchema(ApiModel):
    label: str
    why: str


class SourceSchema(ApiModel):
    path: str
    start_line: int
    source: str


class EvaluateRequest(ApiModel):
    question: str
    points: list[PointSchema]
    answer: str
    sources: list[SourceSchema]
    store: bool = False  # 이 프로젝트의 질문과 답변을 보관해도 된다고 사용자가 골랐는지


class _Out(ApiModel):
    model_config = ConfigDict(from_attributes=True)


class EvidenceSchema(_Out):
    path: str
    start_line: int
    end_line: int


class ResultSchema(_Out):
    verdict: str
    hit: bool
    quote: str | None
    reason: str
    evidence: list[EvidenceSchema]


class EvaluateResponse(_Out):
    results: list[ResultSchema]
    follow_up: str | None


@router.post("/evaluate", response_model=EvaluateResponse)
async def evaluate(
    body: EvaluateRequest, request: Request, service: Annotated[EvaluateService, Depends(get_evaluate_service)],
    user: Annotated[CurrentUser | None, Depends(get_current_user)],
) -> EvaluateResponse:
    started = time.monotonic()
    try:
        result = await service.evaluate(
            body.question,
            [rules.Point(p.label, p.why) for p in body.points],
            body.answer,
            [rules.Source(s.path, s.start_line, s.source) for s in body.sources],
            client=request.client.host if request.client else "unknown",
        )
    except rules.EvaluationError as error:
        metrics.record("evaluate", ok=False, reason=type(error).__name__)
        raise HTTPException(status_code=_STATUS[type(error)], detail=str(error))
    metrics.record(
        "evaluate", ok=True, ms=int((time.monotonic() - started) * 1000),
        points=len(result.results), hit=sum(1 for item in result.results if item.hit),
        # 모델이 "설명했다"고 본 것 중 인용문이 답변에 실제로 있던 것만 hit다
        claimed=sum(1 for item in result.results if item.verdict == "used"),
    )
    consent.keep(
        user.id if user else None, body.store, "evaluate", question=body.question, answer=body.answer,
        result="; ".join(f"{point.label}={item.verdict}:{item.quote or ''}" for point, item in zip(body.points, result.results)),
    )
    return EvaluateResponse.model_validate(result)
