from functools import lru_cache

from apps.interview.adapter.outbound.core_judge import CoreJudge
from apps.interview.app.evaluate_service import EvaluateService
from core.llm import build_llm


@lru_cache(maxsize=1)
def get_evaluate_service() -> EvaluateService:
    return EvaluateService(CoreJudge(build_llm()))
