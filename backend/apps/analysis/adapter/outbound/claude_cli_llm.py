"""core/llm.py의 호출을 분석의 LlmClient로 맞춘다. ClaudeCliLlm은 개발용 헤드리스(`claude -p`)다."""
from apps.analysis.app.ports.output import LlmClient
from apps.analysis.domain.errors import LlmFailed
from apps.analysis.domain.llm import LlmReply, LlmRequest
from core import llm


class CoreLlm(LlmClient):
    def __init__(self, inner: llm.Llm) -> None:
        self._inner = inner

    async def generate(self, request: LlmRequest) -> LlmReply:
        try:
            result = await self._inner.generate(
                llm.Call(
                    request.system, request.prompt, request.schema, request.effort, request.max_tokens,
                    label=request.feature, retry=request.retry,
                )
            )
        except llm.LlmError as error:
            raise LlmFailed(str(error)) from error
        return LlmReply(result.data, result.input_tokens, result.output_tokens)


class ClaudeCliLlm(CoreLlm):
    def __init__(self, model: str, command: tuple[str, ...] = ()) -> None:
        super().__init__(llm.ClaudeCliLlm(model, command))
