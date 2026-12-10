from functools import lru_cache

from apps.accounts.adapter.outbound.github_oauth import GitHubOAuth
from apps.accounts.app.login_service import LoginService
from core.config import get_settings


@lru_cache(maxsize=1)
def get_login_service() -> LoginService:
    settings = get_settings()
    callback = f"{settings.backend_base_url.rstrip('/')}/api/auth/github/callback"
    return LoginService(GitHubOAuth(settings.github_client_id, settings.github_client_secret, callback))
