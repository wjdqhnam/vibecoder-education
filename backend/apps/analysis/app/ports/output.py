from abc import ABC, abstractmethod
from pathlib import Path
from threading import Event

from apps.analysis.domain.job import Collection, Repository
from apps.analysis.domain.llm import LlmReply, LlmRequest
from apps.analysis.domain.outline import ParsedFile


class RepositorySource(ABC):
    @abstractmethod
    async def check(self, repository: Repository, logged_in: bool, token: str | None = None) -> bool:
        """읽을 수 있고 크기 한도 안인지 확인한다. 비공개 저장소면 True. token은 로그인한 사용자의 GitHub 토큰."""

    @abstractmethod
    async def download(self, repository: Repository, destination: Path, token: str | None = None) -> None:
        """저장소를 zip 파일로 내려받는다."""


class ArchiveExtractor(ABC):
    @abstractmethod
    def extract(self, archive: Path, destination: Path, stop: Event, strip_root: bool) -> Collection:
        """분석에 쓸 파일만 푼다. stop이 켜지면 중단한다."""


class CodeParser(ABC):
    @abstractmethod
    def parse(self, language: str, text: str) -> ParsedFile | None:
        """파서가 없는 언어는 None."""


class LlmClient(ABC):
    @abstractmethod
    async def generate(self, request: LlmRequest) -> LlmReply:
        """스키마에 맞는 결과를 돌려준다. 실패하면 LlmFailed."""


class Workspace(ABC):
    @abstractmethod
    def create(self, job_id: str) -> Path: ...

    @abstractmethod
    def remove(self, job_id: str) -> None: ...

    @abstractmethod
    def job_ids(self) -> list[str]: ...


class Recorder(ABC):
    @abstractmethod
    def record(self, kind: str, **props: object) -> None:
        """사용 지표를 남긴다. 숫자와 짧은 코드만 넘긴다."""
