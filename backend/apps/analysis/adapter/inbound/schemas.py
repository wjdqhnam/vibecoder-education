from datetime import datetime
from typing import Any

from pydantic import ConfigDict, Field

from apps.analysis.domain.job import Analysis, Status
from apps.analysis.domain.map import MapNode
from core.schema import ApiModel


class CreateAnalysisRequest(ApiModel):
    source_url: str


class _Part(ApiModel):
    model_config = ConfigDict(from_attributes=True)


class PositionSchema(_Part):
    x: float
    y: float


class WhySchema(_Part):
    choice: str
    alternative: str
    limit: str


class EdgeSchema(_Part):
    # from, to는 파이썬 예약어라 별칭으로 내보낸다
    source: str = Field(serialization_alias="from")
    target: str = Field(serialization_alias="to")
    label: str
    guessed: bool


class PartSchema(_Part):
    id: str
    layer: int
    name: str
    tech: str
    summary: str


class LinkSchema(_Part):
    source: str = Field(serialization_alias="from")
    target: str = Field(serialization_alias="to")
    label: str


class ArchitectureSchema(_Part):
    parts: list[PartSchema]
    links: list[LinkSchema]


class NoteSchema(_Part):
    start: int = Field(serialization_alias="from")
    end: int = Field(serialization_alias="to")
    title: str
    body: str


class EvidenceSchema(_Part):
    path: str
    start_line: int
    end_line: int


class QuestionSchema(_Part):
    id: str
    q: str
    weak: str
    strong: str
    follow_up: str | None = None
    evidence: list[EvidenceSchema] | None = None
    inferred: bool


class PointSchema(_Part):
    label: str
    why: str
    follow: str
    keywords: list[str]


class InterviewItemSchema(_Part):
    question_id: str
    path: list[str]
    points: list[PointSchema]


class CodeSchema(_Part):
    path: str
    start_line: int
    source: str
    notes: list[NoteSchema]


class SegmentSchema(_Part):
    source: str = Field(serialization_alias="from")
    target: str = Field(serialization_alias="to")
    steps: list[str]
    failure: bool


class IoSchema(_Part):
    receives: str
    passes: str
    branches: list[str]


class MapNodeSchema(_Part):
    id: str
    name: str
    tech: str
    summary: str
    pitch: str
    why: WhySchema | None = None
    pos: PositionSchema
    children: list["MapNodeSchema"] | None = None
    edges: list[EdgeSchema] | None = None
    code: CodeSchema | None = None
    flow: bool | None = None
    architecture: ArchitectureSchema | None = None
    segments: list[SegmentSchema] | None = None
    io: IoSchema | None = None
    questions: list[QuestionSchema]
    evidence: list[EvidenceSchema] | None = None
    inferred: bool

    @classmethod
    def dump(cls, node: MapNode) -> dict[str, Any]:
        """응답에 넣는 JSON. 값이 없는 항목은 뺀다."""
        return cls.model_validate(node).model_dump(by_alias=True, exclude_none=True)


class SourceSchema(_Part):
    type: str
    name: str
    url: str | None
    private: bool


class AnalysisSchema(_Part):
    id: str
    created_at: datetime
    source: SourceSchema
    map: MapNodeSchema
    interview: list[InterviewItemSchema]

    @classmethod
    def dump(cls, analysis: Analysis) -> dict[str, Any]:
        data = cls.model_validate(analysis).model_dump(mode="json", by_alias=True)
        data["map"] = MapNodeSchema.dump(analysis.map)  # 지도의 빈 항목은 빼고, source.url의 null은 남긴다
        return data


class AnalysisJobResponse(ApiModel):
    id: str
    status: Status
    queue_position: int | None
    step: int
    error: str | None
    result: dict[str, Any] | None = None  # done일 때의 Analysis
