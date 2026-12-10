from pathlib import Path

import httpx

from apps.analysis.app.ports.output import RepositorySource
from apps.analysis.domain.errors import LimitExceeded, LoginRequired, RepositoryNotFound, UpstreamFailed
from apps.analysis.domain.job import Repository
from apps.analysis.domain.limits import MB, Limits

_FAILED = "GitHub에서 저장소를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요."


class GitHubSource(RepositorySource):
    def __init__(self, limits: Limits, token: str = "", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._limits = limits
        self._token = token  # 요청 한도를 늘리는 용도. 비공개 저장소는 읽지 않는다.
        self._transport = transport

    def _client(self, token: str | None = None) -> httpx.AsyncClient:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "repository-analyzer"}
        if token or self._token:  # 사용자의 토큰이 있으면 그것으로 읽는다
            headers["Authorization"] = f"Bearer {token or self._token}"
        return httpx.AsyncClient(
            base_url="https://api.github.com",
            headers=headers,
            timeout=30,
            follow_redirects=True,
            transport=self._transport,
        )

    async def check(self, repository: Repository, logged_in: bool, token: str | None = None) -> bool:
        try:
            async with self._client(token) as client:
                response = await client.get(f"/repos/{repository.owner}/{repository.name}")
                data = response.json() if response.status_code == 200 else {}
        except (httpx.HTTPError, ValueError) as error:
            raise UpstreamFailed(_FAILED) from error

        # 서버 토큰에 권한이 있어도 비공개 저장소는 없는 것으로 다룬다. 사용자의 토큰으로 읽힌 것만 허용한다
        private = bool(data.get("private"))
        if response.status_code == 404 or (private and not token):
            if logged_in:
                raise RepositoryNotFound("저장소를 찾을 수 없거나 권한이 없습니다.")
            raise LoginRequired("저장소를 찾을 수 없습니다. 비공개 저장소라면 로그인이 필요합니다.")
        if response.status_code != 200:
            raise UpstreamFailed(_FAILED)
        limit = self._limits.repository_bytes
        if data.get("size", 0) * 1024 > limit:  # GitHub의 size는 KB
            raise LimitExceeded(f"저장소가 {limit // MB}MB를 넘습니다. 필요한 폴더만 zip으로 올려 주세요.")
        return private

    async def download(self, repository: Repository, destination: Path, token: str | None = None) -> None:
        received = 0
        try:
            async with self._client(token) as client:
                async with client.stream("GET", f"/repos/{repository.owner}/{repository.name}/zipball") as response:
                    if response.status_code != 200:
                        raise UpstreamFailed(_FAILED)
                    with destination.open("wb") as file:
                        async for chunk in response.aiter_bytes():
                            received += len(chunk)
                            if received > self._limits.download_bytes:
                                raise LimitExceeded("내려받는 크기가 한도를 넘습니다. 필요한 폴더만 zip으로 올려 주세요.")
                            file.write(chunk)
        except httpx.HTTPError as error:
            raise UpstreamFailed(_FAILED) from error
