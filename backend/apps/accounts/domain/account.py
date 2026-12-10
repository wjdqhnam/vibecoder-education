"""로그인 계정. 형식은 docs/specs/api.md의 Me."""
from dataclasses import dataclass, field

PROVIDERS = ("github",)  # google, kakao는 아직 지원하지 않는다


class LoginError(Exception):
    """메시지는 사용자에게 그대로 보여 주는 문장이다."""


class UnknownProvider(LoginError):
    pass


class NotConfigured(LoginError):
    pass


class LoginFailed(LoginError):
    pass


@dataclass(frozen=True)
class Profile:
    """제공사가 알려 준 사용자."""

    provider: str
    provider_id: str
    name: str
    token: str = field(repr=False)  # 저장소를 읽는 토큰. 응답과 로그에 넣지 않는다

    @property
    def user_id(self) -> str:
        return f"{self.provider}:{self.provider_id}"


def check_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise UnknownProvider("아직 지원하지 않는 로그인 방식입니다.")


def same_state(sent: str | None, returned: str | None) -> bool:
    """로그인을 시작한 브라우저가 돌아온 것인지 확인한다."""
    return bool(sent) and sent == returned
