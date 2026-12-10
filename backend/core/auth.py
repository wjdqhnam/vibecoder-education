"""로그인 정보의 공통 접점. 형식은 docs/specs/api.md.

세션은 이 프로세스의 메모리에만 둔다. 쿠키에는 무작위 세션 번호만 담고, GitHub 토큰은 서버 밖으로 나가지 않는다.
서버를 다시 시작하면 모두 로그아웃된다.
"""
import secrets
import time
from dataclasses import dataclass, field

from fastapi import Request

from core import metrics
from core.config import get_settings

SESSION_COOKIE = "vibeon_session"
SESSION_SECONDS = 7 * 24 * 3600
ADMIN_SESSION_SECONDS = 12 * 3600  # 관리자 화면은 로그인한 지 오래되면 다시 로그인하게 한다


@dataclass(frozen=True)
class CurrentUser:
    id: str
    github_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Session:
    user_id: str
    name: str
    provider: str
    github_token: str | None = field(default=None, repr=False)
    expires_at: float = 0.0


_sessions: dict[str, Session] = {}


def open_session(user_id: str, name: str, provider: str, github_token: str | None) -> str:
    """세션을 만들고 쿠키에 담을 번호를 돌려준다."""
    now = time.time()
    for key in [key for key, session in _sessions.items() if session.expires_at <= now]:
        del _sessions[key]
    session_id = secrets.token_urlsafe(32)
    _sessions[session_id] = Session(user_id, name, provider, github_token, now + SESSION_SECONDS)
    return session_id


def read_session(session_id: str | None) -> Session | None:
    session = _sessions.get(session_id or "")
    if session is None or session.expires_at <= time.time():
        _sessions.pop(session_id or "", None)
        return None
    return session


def close_session(session_id: str | None) -> None:
    _sessions.pop(session_id or "", None)


def close_user_sessions(user_id: str) -> None:
    """탈퇴: 그 사용자의 세션과 토큰을 모두 지운다."""
    for key in [key for key, session in _sessions.items() if session.user_id == user_id]:
        del _sessions[key]


def get_current_user(request: Request) -> CurrentUser | None:
    """FastAPI 의존성. 로그인하지 않았으면 None."""
    session = read_session(request.cookies.get(SESSION_COOKIE))
    return CurrentUser(session.user_id, session.github_token) if session else None


def is_admin(user_id: str) -> bool:
    """환경 변수 ADMIN_USERS나 관리자 화면에서 추가한 목록에 든 사용자인지."""
    listed = f"{get_settings().admin_users},{metrics.setting('admins') or ''}"
    return user_id in {name.strip() for name in listed.split(",") if name.strip()}


def is_owner(user_id: str) -> bool:
    """환경 변수에 적힌 관리자. 설정과 관리자 목록은 이 사람만 바꾼다."""
    return user_id in {name.strip() for name in get_settings().admin_users.split(",") if name.strip()}


def session_age(session_id: str | None) -> float | None:
    """로그인한 뒤 지난 시간(초). 세션이 없으면 None."""
    session = read_session(session_id)
    return None if session is None else time.time() - (session.expires_at - SESSION_SECONDS)
