from abc import ABC, abstractmethod

from apps.accounts.domain.account import Profile


class IdentityProvider(ABC):
    @abstractmethod
    def authorize_url(self, state: str) -> str:
        """제공사의 로그인 화면 주소. 설정이 없으면 NotConfigured."""

    @abstractmethod
    async def profile(self, code: str) -> Profile:
        """돌아온 코드를 토큰으로 바꾸고 사용자를 확인한다. 실패하면 LoginFailed."""
