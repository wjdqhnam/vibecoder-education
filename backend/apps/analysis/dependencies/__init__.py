import tempfile
from functools import lru_cache
from pathlib import Path

from apps.analysis.adapter.outbound.claude_cli_llm import CoreLlm
from apps.analysis.adapter.outbound.core_recorder import CoreRecorder
from apps.analysis.adapter.outbound.github_source import GitHubSource
from apps.analysis.adapter.outbound.language_pack_parser import LanguagePackParser
from apps.analysis.adapter.outbound.temp_workspace import TempWorkspace
from apps.analysis.adapter.outbound.tree_sitter_parser import TreeSitterParser
from apps.analysis.adapter.outbound.zip_extractor import ZipExtractor
from apps.analysis.app.job_service import JobService
from apps.analysis.app.llm_gateway import LlmGateway
from apps.analysis.app.map_builder import MapBuilder
from apps.analysis.app.outline_builder import OutlineBuilder
from apps.analysis.app.ports.output import LlmClient
from apps.analysis.domain.limits import Limits
from core.config import get_settings
from core.llm import build_llm

# 헤드리스는 호출마다 claude 프로세스가 떠서 동시 호출을 줄인다
CLI_PARALLEL = 6


def build_llm_client() -> LlmClient:
    return CoreLlm(build_llm())


@lru_cache(maxsize=1)
def get_llm_gateway() -> LlmGateway:
    limits = Limits()
    parallel = CLI_PARALLEL if get_settings().llm_provider == "claude-cli" else limits.llm_parallel
    return LlmGateway(build_llm_client(), limits.llm_input_chars, parallel, limits.llm_seconds)


def get_map_builder() -> MapBuilder:
    return MapBuilder(get_llm_gateway())


@lru_cache(maxsize=1)
def get_job_service() -> JobService:
    limits = Limits()
    return JobService(
        mapper=get_map_builder(),
        source=GitHubSource(limits, token=get_settings().github_token),
        extractor=ZipExtractor(limits),
        outliner=OutlineBuilder(TreeSitterParser(fallback=LanguagePackParser())),
        workspace=TempWorkspace(Path(tempfile.gettempdir()) / "vibeon-jobs"),
        limits=limits,
        recorder=CoreRecorder(),
    )
