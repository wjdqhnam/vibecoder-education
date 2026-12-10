"""GitHub OAuth. 비공개 저장소를 읽으려면 repo 권한이 필요하다(OAuth App은 읽기만 따로 받을 수 없다)."""
from urllib.parse import urlencode

import httpx

from apps.accounts.app.ports.output import IdentityProvider
from apps.accounts.domain.account import LoginFailed, NotConfigured, Profile

_FAILED = "GitHub 로그인에 실패했습니다. 다시 시도해 주세요."


class GitHubOAuth(IdentityProvider):
    def __init__(
        self, client_id: str, client_secret: str, callback_url: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._callback_url = callback_url
        self._transport = transport

    def authorize_url(self, state: str) -> str:
        if not self._client_id or not self._client_secret:
            raise NotConfigured("GitHub 로그인이 아직 설정되지 않았습니다.")
        query = urlencode({
            "client_id": self._client_id, "redirect_uri": self._callback_url, "scope": "read:user repo", "state": state,
        })
        return f"https://github.com/login/oauth/authorize?{query}"

    async def profile(self, code: str) -> Profile:
        try:
            async with httpx.AsyncClient(timeout=15, transport=self._transport) as client:
                granted = await client.post(
                    "https://github.com/login/oauth/access_token",
                    headers={"Accept": "application/json"},
                    data={"client_id": self._client_id, "client_secret": self._client_secret, "code": code,
                          "redirect_uri": self._callback_url},
                )
                token = granted.json().get("access_token") if granted.status_code == 200 else None
                if not token:
                    raise LoginFailed(_FAILED)
                found = await client.get(
                    "https://api.github.com/user",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                             "User-Agent": "repository-analyzer"},
                )
                user = found.json() if found.status_code == 200 else {}
        except (httpx.HTTPError, ValueError, AttributeError) as error:
            raise LoginFailed(_FAILED) from error
        if not user.get("id"):
            raise LoginFailed(_FAILED)
        return Profile("github", str(user["id"]), user.get("name") or user.get("login") or "GitHub 사용자", token)
