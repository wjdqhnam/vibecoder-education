"""GitHub 로그인과 비공개 저장소 분석. 네트워크 없이 돈다."""
import asyncio
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.accounts.adapter.inbound.api import STATE_COOKIE
from apps.accounts.adapter.outbound.github_oauth import GitHubOAuth
from apps.accounts.app.login_service import LoginService
from apps.accounts.app.ports.output import IdentityProvider
from apps.accounts.dependencies import get_login_service
from apps.accounts.domain.account import LoginFailed, NotConfigured, Profile
from apps.analysis.adapter.outbound.github_source import GitHubSource
from apps.analysis.dependencies import get_job_service
from apps.analysis.domain.errors import LoginRequired
from apps.analysis.domain.job import Repository
from apps.analysis.domain.limits import Limits
from core import auth
from main import app
from tests.integration.test_analyses import FakeSource, make_service

TOKEN = "gho_user_token_value"


class FakeProvider(IdentityProvider):
    def __init__(self, user="1", configured=True):
        self.user, self.configured, self.codes = user, configured, []

    def authorize_url(self, state):
        if not self.configured:
            raise NotConfigured("설정 없음")
        return f"https://github.com/login/oauth/authorize?state={state}"

    async def profile(self, code):
        self.codes.append(code)
        if code == "bad":
            raise LoginFailed("실패")
        return Profile("github", self.user, "영", TOKEN)


@pytest.fixture
def site(tmp_path):
    provider = FakeProvider()
    service, _ = make_service(tmp_path, source=PrivateSource())
    app.dependency_overrides[get_login_service] = lambda: LoginService(provider)
    app.dependency_overrides[get_job_service] = lambda: service
    auth._sessions.clear()
    try:
        yield provider, service
    finally:
        app.dependency_overrides.clear()
        auth._sessions.clear()


def log_in(client, code="good"):
    started = client.get("/api/auth/github/login", follow_redirects=False)
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    return client.get(f"/api/auth/github/callback?code={code}&state={state}", follow_redirects=False)


def test_login_sets_a_session_and_me_never_shows_the_token(site):
    with TestClient(app) as client:
        assert client.get("/api/me").status_code == 401
        started = client.get("/api/auth/github/login", follow_redirects=False)
        assert started.status_code == 303 and STATE_COOKIE in started.cookies
        assert "httponly" in started.headers["set-cookie"].lower()

        done = log_in(client)
        assert done.headers["location"] == "http://localhost:3000/"
        assert auth.SESSION_COOKIE in done.cookies and TOKEN not in done.headers["set-cookie"]
        me = client.get("/api/me")
        assert me.json() == {"id": "github:1", "name": "영", "provider": "github", "githubRepoAccess": True,
                                 "admin": False}
        assert TOKEN not in me.text and TOKEN not in repr(auth.read_session(client.cookies[auth.SESSION_COOKIE]))

        assert client.post("/api/auth/logout").status_code == 204
        assert client.get("/api/me").status_code == 401 and auth._sessions == {}


@pytest.mark.parametrize("query", ["code=good&state=wrong", "state=x", "code=bad&state={state}"])
def test_failed_login_goes_back_with_an_error_mark(site, query):
    with TestClient(app) as client:
        started = client.get("/api/auth/github/login", follow_redirects=False)
        state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
        done = client.get(f"/api/auth/github/callback?{query.format(state=state)}", follow_redirects=False)
        assert done.headers["location"] == "http://localhost:3000/?loginError=1"
        assert client.get("/api/me").status_code == 401


def test_unknown_provider_and_missing_settings(site):
    provider, _ = site
    with TestClient(app) as client:
        assert client.get("/api/auth/kakao/login", follow_redirects=False).status_code == 404
        provider.configured = False
        failed = client.get("/api/auth/github/login", follow_redirects=False)
        assert failed.headers["location"].endswith("?loginError=1")


def test_leaving_removes_every_session_of_the_user(site):
    with TestClient(app) as first, TestClient(app) as second:
        log_in(first)
        log_in(second)
        assert first.delete("/api/me").status_code == 204
        assert second.get("/api/me").status_code == 401
        assert first.delete("/api/me").status_code == 401


def test_expired_session_is_logged_out(site):
    session_id = auth.open_session("github:1", "영", "github", TOKEN)
    auth._sessions[session_id] = auth.Session("github:1", "영", "github", TOKEN, time.time() - 1)
    assert auth.read_session(session_id) is None and auth._sessions == {}


# GitHub와 주고받기


def test_github_oauth_exchanges_the_code_and_reads_the_user():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "github.com":
            return httpx.Response(200, json={"access_token": TOKEN})
        return httpx.Response(200, json={"id": 7, "login": "young", "name": None})

    oauth = GitHubOAuth("id", "secret", "http://localhost:8000/api/auth/github/callback", httpx.MockTransport(handler))
    query = parse_qs(urlparse(oauth.authorize_url("s1")).query)
    assert query["state"] == ["s1"] and query["scope"] == ["read:user repo"]
    profile = asyncio.run(oauth.profile("c1"))
    assert (profile.user_id, profile.name, profile.token) == ("github:7", "young", TOKEN)
    assert TOKEN not in repr(profile)
    assert b"code=c1" in seen[0].content and seen[1].headers["authorization"] == f"Bearer {TOKEN}"

    with pytest.raises(NotConfigured):
        GitHubOAuth("", "", "x").authorize_url("s")
    refused = GitHubOAuth("id", "secret", "x", httpx.MockTransport(lambda r: httpx.Response(200, json={"error": "bad"})))
    with pytest.raises(LoginFailed):
        asyncio.run(refused.profile("c"))


def test_private_repository_is_read_only_with_the_users_token():
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"private": True, "size": 1})

    source = GitHubSource(Limits(), token="server-token", transport=httpx.MockTransport(handler))
    assert asyncio.run(source.check(Repository("o", "r"), True, TOKEN)) is True
    assert seen == [f"Bearer {TOKEN}"]
    # 서버 토큰으로 보이는 비공개 저장소는 없는 것으로 다룬다
    with pytest.raises(LoginRequired):
        asyncio.run(source.check(Repository("o", "r"), False))


# 비공개 저장소의 작업은 본인에게만


class PrivateSource(FakeSource):
    """토큰이 있으면 비공개 저장소로 답한다."""

    def __init__(self):
        super().__init__()
        self.tokens = []

    async def check(self, repository, logged_in, token=None):
        return token is not None

    async def download(self, repository, destination, token=None):
        self.tokens.append(token)
        await super().download(repository, destination, token)


def test_private_job_is_shown_only_to_its_owner(site):
    provider, service = site
    with TestClient(app) as owner, TestClient(app) as other, TestClient(app) as anonymous:
        log_in(owner)
        provider.user = "2"
        log_in(other)

        created = owner.post("/api/analyses", json={"sourceUrl": "https://github.com/owner/repo"})
        assert created.status_code == 202 and TOKEN not in created.text
        job_id = created.json()["id"]
        for _ in range(200):
            if owner.get(f"/api/analyses/{job_id}").json()["status"] in ("done", "failed"):
                break
            time.sleep(0.01)

        assert owner.get(f"/api/analyses/{job_id}").status_code == 200
        assert other.get(f"/api/analyses/{job_id}").status_code == 404
        assert anonymous.get(f"/api/analyses/{job_id}").status_code == 401
        assert other.delete(f"/api/analyses/{job_id}").status_code == 404
        assert anonymous.delete(f"/api/analyses/{job_id}").status_code == 401
        # 사용자의 토큰으로 내려받고, 그 뒤에는 들고 있지 않는다
        assert service._source.tokens == [TOKEN] and service.get(job_id, "github:1").token is None
        assert TOKEN not in json.dumps(owner.get(f"/api/analyses/{job_id}").json())
        assert owner.delete(f"/api/analyses/{job_id}").status_code == 204


def test_public_job_stays_open_to_anyone_with_the_id(site):
    with TestClient(app) as anonymous, TestClient(app) as member:
        job_id = anonymous.post("/api/analyses", json={"sourceUrl": "https://github.com/owner/repo"}).json()["id"]
        log_in(member)
        assert member.get(f"/api/analyses/{job_id}").status_code == 200
        assert anonymous.get(f"/api/analyses/{job_id}").status_code == 200
