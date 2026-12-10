from functools import lru_cache

from apps.rag.adapter.outbound.core_answerer import CoreAnswerer
from apps.rag.app.ask_service import AskService
from core.llm import build_llm


@lru_cache(maxsize=1)
def get_ask_service() -> AskService:
    return AskService(CoreAnswerer(build_llm()))
