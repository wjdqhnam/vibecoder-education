from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from apps.accounts.app.login_service import LoginService
from apps.accounts.dependencies import get_login_service
from apps.accounts.domain import account as rules
from core import auth, consent, metrics
from core.config import get_settings
from core.schema import ApiModel

# 형식은 docs/specs/api.md
router = APIRouter(prefix="/api", tags=["accounts"])

STATE_COOKIE = "vibeon_login_state"
_STATE_SECONDS = 600
_LOGIN_REQUIRED = "로그인이 필요합니다."

Service = Annotated[LoginService, Depends(get_login_service)]


class Me(ApiModel):
    id: str
    name: str
    provider: str
    github_repo_access: bool
    admin: bool


def _cookie(response: Response, name: str, value: str, seconds: int) -> None:
    # 개발(http://localhost)에서는 Secure 쿠키가 저장되지 않는다
    secure = get_settings().frontend_base_url.startswith("https://")
    response.set_cookie(name, value, max_age=seconds, httponly=True, secure=secure, samesite="lax", path="/")


def _home(failed: bool = False) -> RedirectResponse:
    base = get_settings().frontend_base_url.rstrip("/")
    return RedirectResponse(f"{base}/?loginError=1" if failed else f"{base}/", status_code=303)


@router.get("/auth/{provider}/login")
def login(provider: str, service: Service) -> RedirectResponse:
    try:
        url, state = service.start(provider)
    except rules.UnknownProvider as error:
        raise HTTPException(status_code=404, detail=str(error))
    except rules.LoginError:
        return _home(failed=True)
    response = RedirectResponse(url, status_code=303)
    _cookie(response, STATE_COOKIE, state, _STATE_SECONDS)
    return response


@router.get("/auth/{provider}/callback")
async def callback(
    provider: str, request: Request, service: Service, code: str | None = None, state: str | None = None
) -> RedirectResponse:
    try:
        profile = await service.finish(provider, code, state, request.cookies.get(STATE_COOKIE))
    except rules.UnknownProvider as error:
        raise HTTPException(status_code=404, detail=str(error))
    except rules.LoginError:
        metrics.record("login", provider=provider, ok=False)
        response = _home(failed=True)
        response.delete_cookie(STATE_COOKIE, path="/")
        return response
    auth.close_session(request.cookies.get(auth.SESSION_COOKIE))  # 다른 계정으로 로그인해 있었으면 바꾼다
    metrics.record("login", provider=provider, ok=True)
    session_id = auth.open_session(profile.user_id, profile.name, profile.provider, profile.token)
    response = _home()
    response.delete_cookie(STATE_COOKIE, path="/")
    _cookie(response, auth.SESSION_COOKIE, session_id, auth.SESSION_SECONDS)
    return response


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    auth.close_session(request.cookies.get(auth.SESSION_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")


@router.get("/me", response_model=Me)
def me(request: Request) -> Me:
    session = auth.read_session(request.cookies.get(auth.SESSION_COOKIE))
    if session is None:
        raise HTTPException(status_code=401, detail=_LOGIN_REQUIRED)
    return Me(
        id=session.user_id, name=session.name, provider=session.provider,
        github_repo_access=session.github_token is not None, admin=auth.is_admin(session.user_id),
    )


@router.delete("/me", status_code=204)
def leave(request: Request, response: Response) -> None:
    session = auth.read_session(request.cookies.get(auth.SESSION_COOKIE))
    if session is None:
        raise HTTPException(status_code=401, detail=_LOGIN_REQUIRED)
    consent.forget(session.user_id)  # 동의 기록과 보관한 질문·답변도 지운다
    auth.close_user_sessions(session.user_id)
    response.delete_cookie(auth.SESSION_COOKIE, path="/")


class Consent(ApiModel):
    keep_text: bool  # 질문과 답변 보관 (선택)
    training: bool  # 보관한 내용을 모델 학습에 써도 되는지 (선택)


def _user_id(request: Request) -> str:
    session = auth.read_session(request.cookies.get(auth.SESSION_COOKIE))
    if session is None:
        raise HTTPException(status_code=401, detail=_LOGIN_REQUIRED)
    return session.user_id


@router.get("/me/consent", response_model=Consent)
def read_consent(request: Request) -> Consent:
    keep_text, training = consent.read(_user_id(request))
    return Consent(keep_text=keep_text, training=training)


@router.put("/me/consent", response_model=Consent)
def write_consent(body: Consent, request: Request) -> Consent:
    """보관을 끄면 그동안 보관한 질문과 답변을 바로 지운다."""
    consent.write(_user_id(request), body.keep_text, body.training)
    return read_consent(request)
