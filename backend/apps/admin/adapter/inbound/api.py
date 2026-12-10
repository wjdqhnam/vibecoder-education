from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from apps.admin.app.admin_service import AdminService
from apps.admin.dependencies import get_admin_service
from apps.admin.domain import summary as rules
from core import auth
from core.schema import ApiModel

# 형식은 docs/specs/api.md
router = APIRouter(prefix="/api", tags=["admin"])

Service = Annotated[AdminService, Depends(get_admin_service)]


class EventRequest(ApiModel):
    kind: str
    props: dict[str, Any] = {}


class AuditSchema(ApiModel):
    at: datetime
    actor: str
    action: str


class NoteSchema(ApiModel):
    id: int
    at: datetime
    area: str
    text: str
    done: bool
    actor: str


class NoteRequest(ApiModel):
    area: str
    text: str


class NoteDone(ApiModel):
    done: bool


class SettingRequest(ApiModel):
    name: str
    value: Any


class PendingSchema(ApiModel):
    name: str
    value: str
    actor: str


class SettingsSchema(ApiModel):
    values: dict[str, str]
    can_edit: bool  # 환경 변수에 적힌 관리자만 바꾼다
    needs_approval: bool  # 등록된 관리자가 둘 이상이면 다른 관리자의 승인이 필요하다
    pending: list[PendingSchema]


def _admin(request: Request) -> str:
    """관리자의 사용자 id. 로그인한 지 오래됐으면 다시 로그인하게 한다."""
    session_id = request.cookies.get(auth.SESSION_COOKIE)
    session = auth.read_session(session_id)
    if session is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    if not auth.is_admin(session.user_id):
        raise HTTPException(status_code=403, detail="관리자만 볼 수 있습니다.")
    if (auth.session_age(session_id) or 0) > auth.ADMIN_SESSION_SECONDS:
        raise HTTPException(status_code=401, detail="관리자 화면은 다시 로그인해야 볼 수 있습니다.")
    return session.user_id


Admin = Annotated[str, Depends(_admin)]


def _owner(actor: str) -> str:
    if not auth.is_owner(actor):
        raise HTTPException(status_code=403, detail="설정은 서버에 등록된 관리자만 바꿀 수 있습니다.")
    return actor


@router.post("/events", status_code=204)
def track(body: EventRequest, request: Request, service: Service) -> None:
    try:
        service.track(body.kind, body.props, client=request.client.host if request.client else "unknown")
    except rules.InvalidEvent as error:
        raise HTTPException(status_code=422, detail=str(error))
    except rules.RateLimited as error:
        raise HTTPException(status_code=429, detail=str(error))


@router.get("/admin/summary")
def summary(actor: Admin, service: Service, days: int = 7) -> dict[str, Any]:
    return service.summary(days, actor)


def _settings(service: AdminService, actor: str, viewed: bool = False) -> SettingsSchema:
    values, pending = service.settings(actor if viewed else None)
    return SettingsSchema(
        values=values, can_edit=auth.is_owner(actor), needs_approval=service.needs_approval(),
        pending=[PendingSchema(name=name, value=value, actor=who) for name, value, who in pending],
    )


@router.get("/admin/settings", response_model=SettingsSchema)
def settings(actor: Admin, service: Service) -> SettingsSchema:
    return _settings(service, actor, viewed=True)


@router.put("/admin/settings", response_model=SettingsSchema)
def change_setting(body: SettingRequest, actor: Admin, service: Service) -> SettingsSchema:
    try:
        service.change_setting(body.name, body.value, _owner(actor))
    except rules.InvalidSetting as error:
        raise HTTPException(status_code=422, detail=str(error))
    return _settings(service, actor)


@router.post("/admin/settings/{name}/approve", response_model=SettingsSchema)
def approve_setting(name: str, actor: Admin, service: Service) -> SettingsSchema:
    try:
        service.approve_setting(name, _owner(actor))
    except rules.InvalidSetting as error:
        raise HTTPException(status_code=409, detail=str(error))
    return _settings(service, actor)


@router.delete("/admin/settings/{name}/pending", response_model=SettingsSchema)
def reject_setting(name: str, actor: Admin, service: Service) -> SettingsSchema:
    try:
        service.reject_setting(name, _owner(actor))
    except rules.InvalidSetting as error:
        raise HTTPException(status_code=409, detail=str(error))
    return _settings(service, actor)


def _notes(service: AdminService) -> list[NoteSchema]:
    return [
        NoteSchema(id=note_id, at=datetime.fromtimestamp(at, UTC), area=area, text=text, done=done, actor=actor)
        for note_id, at, area, text, done, actor in service.notes()
    ]


@router.get("/admin/notes", response_model=list[NoteSchema])
def notes(actor: Admin, service: Service) -> list[NoteSchema]:
    return _notes(service)


@router.post("/admin/notes", response_model=list[NoteSchema])
def add_note(body: NoteRequest, actor: Admin, service: Service) -> list[NoteSchema]:
    try:
        service.add_note(body.area, body.text, actor)
    except rules.InvalidSetting as error:
        raise HTTPException(status_code=422, detail=str(error))
    return _notes(service)


@router.patch("/admin/notes/{note_id}", response_model=list[NoteSchema])
def finish_note(note_id: int, body: NoteDone, actor: Admin, service: Service) -> list[NoteSchema]:
    if not service.finish_note(note_id, body.done, actor):
        raise HTTPException(status_code=404, detail="기록을 찾을 수 없습니다.")
    return _notes(service)


@router.get("/admin/audits", response_model=list[AuditSchema])
def audits(actor: Admin, service: Service) -> list[AuditSchema]:
    return [
        AuditSchema(at=datetime.fromtimestamp(at, UTC), actor=who, action=action)
        for at, who, action in service.audits(actor)
    ]


@router.get("/admin/export.csv")
def export(actor: Admin, service: Service, days: int = 30) -> Response:
    return Response(
        service.export(days, actor), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="vibeon-metrics-{days}d.csv"'},
    )
