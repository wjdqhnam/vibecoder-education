"""제공사 로그인의 시작과 끝. 세션은 inbound에서 core/auth.py로 만든다."""
import secrets

from apps.accounts.app.ports.output import IdentityProvider
from apps.accounts.domain import account as rules
from apps.accounts.domain.account import Profile


class LoginService:
    def __init__(self, github: IdentityProvider) -> None:
        self._providers = {"github": github}

    def start(self, provider: str) -> tuple[str, str]:
        """(제공사 화면 주소, 쿠키에 넣어 둘 state)."""
        rules.check_provider(provider)
        state = secrets.token_urlsafe(24)
        return self._providers[provider].authorize_url(state), state

    async def finish(self, provider: str, code: str | None, state: str | None, sent_state: str | None) -> Profile:
        rules.check_provider(provider)
        if not code or not rules.same_state(sent_state, state):
            raise rules.LoginFailed("로그인을 확인하지 못했습니다. 다시 시도해 주세요.")
        return await self._providers[provider].profile(code)
