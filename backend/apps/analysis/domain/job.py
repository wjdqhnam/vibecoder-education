import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from apps.analysis.domain.errors import InvalidSource
from apps.analysis.domain.map import InterviewItem, MapNode

Status = Literal["queued", "running", "done", "failed"]


@dataclass(frozen=True)
class Repository:
    owner: str
    name: str


@dataclass(frozen=True)
class Collection:
    """수집 결과. 파일 내용은 작업 폴더에 있고 여기에는 경로만 둔다."""

    files: tuple[str, ...]
    source_files: int
    total_bytes: int = 0


@dataclass(frozen=True)
class AnalysisSource:
    type: Literal["github", "zip"]
    name: str
    url: str | None  # zip이면 None
    private: bool


@dataclass(frozen=True)
class Analysis:
    id: str
    created_at: datetime
    source: AnalysisSource
    map: MapNode
    interview: tuple[InterviewItem, ...] = ()


@dataclass
class Job:
    id: str
    source_name: str
    repository: Repository | None  # zip이면 None
    status: Status = "queued"
    step: int = 0
    error: str | None = None
    queued_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    collection: Collection | None = None
    result: Analysis | None = None
    owner: str | None = None  # 비공개 저장소를 요청한 사용자. 이 사람에게만 돌려준다
    token: str | None = field(default=None, repr=False)  # 내려받을 때만 쓰고 지운다


_REPOSITORY_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")


def parse_repository_url(url: str) -> Repository:
    match = _REPOSITORY_URL.fullmatch(url.strip())
    if not match or match.group(2) in {".", ".."}:
        raise InvalidSource("GitHub 저장소 주소 형식이 아닙니다. 예: https://github.com/owner/repo")
    return Repository(owner=match.group(1), name=match.group(2))
