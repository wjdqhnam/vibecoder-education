"""Anthropic API 어댑터. 호출은 core/llm.py가 한다."""
import anthropic

from apps.analysis.adapter.outbound.claude_cli_llm import CoreLlm
from core import llm


class AnthropicLlm(CoreLlm):
    def __init__(self, api_key: str, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        super().__init__(llm.AnthropicLlm(api_key, model, client))
