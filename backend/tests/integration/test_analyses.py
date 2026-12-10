"""분석 수집과 작업 API. LLM과 네트워크 없이 돈다."""
import asyncio
import io
import stat
import time
import zipfile
from dataclasses import replace
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.analysis.adapter.outbound.github_source import GitHubSource
from apps.analysis.adapter.outbound.temp_workspace import TempWorkspace
from apps.analysis.adapter.outbound.tree_sitter_parser import TreeSitterParser
from apps.analysis.adapter.outbound.zip_extractor import ZipExtractor
from apps.analysis.app.job_service import NOT_READY, TIMED_OUT, JobService
from apps.analysis.app.outline_builder import OutlineBuilder
from apps.analysis.app.ports.output import RepositorySource
from apps.analysis.dependencies import get_job_service
from apps.analysis.domain.errors import (
    InvalidSource,
    JobNotFound,
    LimitExceeded,
    LoginRequired,
    QueueFull,
    RepositoryNotFound,
    UpstreamFailed,
)
from apps.analysis.domain.job import Repository
from apps.analysis.domain.limits import Limits
from main import app

URL = "https://github.com/owner/repo"


def make_zip(entries: dict[str, bytes | str], compression=zipfile.ZIP_STORED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as zipped:
        for name, data in entries.items():
            zipped.writestr(name, data)
    return buffer.getvalue()


def extract(tmp_path, data: bytes, limits: Limits = Limits(), strip_root=False):
    archive = tmp_path / "a.zip"
    archive.write_bytes(data)
    return ZipExtractor(limits).extract(archive, tmp_path / "out", Event(), strip_root)


class FakeSource(RepositorySource):
    """hold가 켜져 있으면 release()를 부를 때까지 내려받기가 끝나지 않는다."""

    def __init__(self, hold: bool = False) -> None:
        self.hold = hold
        self._released: asyncio.Event | None = None

    @property
    def released(self) -> asyncio.Event:
        self._released = self._released or asyncio.Event()
        return self._released

    async def check(self, repository, logged_in, token=None):
        pass

    async def download(self, repository, destination, token=None):
        destination.write_bytes(make_zip({"owner-repo-abc/main.py": "print(1)\n"}))
        if self.hold:
            await self.released.wait()


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def make_service(tmp_path, source=None, limits=Limits(), clock=None):
    workspace = TempWorkspace(tmp_path / "jobs")
    service = JobService(
        source or FakeSource(),
        ZipExtractor(limits),
        OutlineBuilder(TreeSitterParser()),
        workspace,
        limits,
        **({"clock": clock} if clock else {}),
    )
    return service, workspace


async def settle(service):
    while service._tasks or service._waiting:
        await asyncio.sleep(0.01)


# 압축 해제


def test_extract_keeps_code_and_drops_the_rest(tmp_path):
    result = extract(
        tmp_path,
        make_zip(
            {
                "src/main.py": 'API_KEY = "abcdefgh12345678"\n',
                "src/main.rs": "fn main() {}\n",
                "README.md": "hello",
                "node_modules/x/index.js": "x",
                "dist/bundle.js": "x",
                ".env": "SECRET=1",
                "package-lock.json": "{}",
                "image.dat": b"\x00\x01\x02",
                "big.py": "#" * (Limits().file_bytes + 1),
            }
        ),
    )
    assert result.files == ("README.md", "src/main.py", "src/main.rs")
    assert result.source_files == 2
    assert "abcdefgh12345678" not in (tmp_path / "out/src/main.py").read_text(encoding="utf-8")
    assert not (tmp_path / "out/.env").exists()


def test_github_root_folder_is_stripped(tmp_path):
    assert extract(tmp_path, make_zip({"owner-repo-abc/app.py": "x=1"}), strip_root=True).files == ("app.py",)


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "/etc/passwd", "C:/evil.py", "..\\evil.py"])
def test_path_traversal_is_rejected(tmp_path, name):
    with pytest.raises(InvalidSource):
        extract(tmp_path, make_zip({"ok.py": "x", name: "x"}))
    assert not (tmp_path / "evil.py").exists()


def test_symlink_is_skipped(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        link = zipfile.ZipInfo("link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        zipped.writestr(link, "/etc/passwd")
        zipped.writestr("ok.py", "x")
    assert extract(tmp_path, buffer.getvalue()).files == ("ok.py",)


@pytest.mark.parametrize(
    "limits, entries",
    [
        (replace(Limits(), total_files=2), {"a.py": "1", "b.py": "2", "c.py": "3"}),
        (replace(Limits(), unzipped_bytes=10), {"a.py": "x" * 11}),
        (replace(Limits(), source_files=1), {"a.py": "1", "b.py": "2"}),
    ],
)
def test_limits(tmp_path, limits, entries):
    with pytest.raises(LimitExceeded):
        extract(tmp_path, make_zip(entries), limits)


def test_zip_bomb_is_rejected_by_ratio(tmp_path):
    bomb = make_zip({"a.py": "0" * (5 * 1024 * 1024)}, zipfile.ZIP_DEFLATED)
    with pytest.raises(LimitExceeded, match="압축률"):
        extract(tmp_path, bomb)


@pytest.mark.parametrize("data", [b"not a zip", make_zip({"a.py": "x"})[:40], make_zip({"README.md": "x"})])
def test_unusable_archive(tmp_path, data):
    with pytest.raises(InvalidSource):
        extract(tmp_path, data)


# 작업과 삭제


def test_queue_positions_and_capacity(tmp_path):
    async def scenario():
        source = FakeSource(hold=True)
        many = replace(Limits(), analyses_per_client_hour=100, analyses_total_hour=100)
        service, workspace = make_service(tmp_path, source, many)
        jobs = [await service.submit_repository(URL, False) for _ in range(13)]
        assert [job.status for job in jobs[:3]] == ["running"] * 3
        assert [service.queue_position(job.id) for job in jobs[:5]] == [None, None, None, 1, 2]
        assert service.queue_position(jobs[-1].id) == 10
        with pytest.raises(QueueFull):
            await service.submit_repository(URL, False)
        with pytest.raises(QueueFull):
            service.reserve_upload()
        source.released.set()
        await settle(service)
        assert {(job.status, job.error, job.step) for job in jobs} == {("failed", NOT_READY, 1)}
        assert workspace.job_ids() == []

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", [None, UpstreamFailed("실패"), RuntimeError("boom")])
def test_folder_is_removed_after_success_and_errors(tmp_path, failure):
    class Source(FakeSource):
        async def download(self, repository, destination, token=None):
            await super().download(repository, destination, token)
            if failure:
                raise failure

    async def scenario():
        service, workspace = make_service(tmp_path, Source())
        job = await service.submit_repository(URL, False)
        await settle(service)
        assert job.status == "failed"
        assert workspace.job_ids() == []

    asyncio.run(scenario())


def test_timeout_removes_folder(tmp_path):
    async def scenario():
        service, workspace = make_service(tmp_path, FakeSource(hold=True), replace(Limits(), job_seconds=0.05))
        job = await service.submit_repository(URL, False)
        await settle(service)
        assert job.error == TIMED_OUT
        assert workspace.job_ids() == []

    asyncio.run(scenario())


@pytest.mark.parametrize("started", [True, False])
def test_cancel_removes_folder_and_starts_next(tmp_path, started):
    async def scenario():
        service, workspace = make_service(tmp_path, FakeSource(hold=True), replace(Limits(), running_jobs=1))
        first = await service.submit_repository(URL, False)
        second = await service.submit_repository(URL, False)
        if started:
            await asyncio.sleep(0.02)
            assert workspace.job_ids() == [first.id]
        await service.cancel(first.id)
        assert first.id not in workspace.job_ids()
        with pytest.raises(JobNotFound):
            service.get(first.id)
        await asyncio.sleep(0.02)
        assert second.status == "running"
        await service.shutdown()
        assert workspace.job_ids() == []

    asyncio.run(scenario())


def test_sweep_keeps_queued_uploads_and_removes_old_ones(tmp_path):
    async def scenario():
        clock = Clock()
        limits = replace(Limits(), running_jobs=1)
        service, workspace = make_service(tmp_path, FakeSource(hold=True), limits, clock)
        running = await service.submit_repository(URL, False)
        job_id, archive = service.reserve_upload()
        archive.write_bytes(make_zip({"a.py": "x"}))
        queued = await service.submit_upload(job_id, "a.zip")
        workspace.create("orphan")
        await asyncio.sleep(0.02)

        clock.now = limits.folder_seconds - 1
        await service.sweep()
        assert sorted(workspace.job_ids()) == sorted([running.id, queued.id])
        assert running.status == "running"

        # 대기 중인 작업은 오래 기다려도 지우지 않는다. 시작한 지 오래된 작업은 끊는다.
        clock.now = limits.folder_seconds + 1
        await service.sweep()
        assert running.error == TIMED_OUT
        await settle(service)
        assert queued.error == NOT_READY

        clock.now += limits.result_seconds + 1
        await service.sweep()
        with pytest.raises(JobNotFound):
            service.get(queued.id)

    asyncio.run(scenario())


# GitHub


def github(handler, limits=Limits()):
    return GitHubSource(limits, transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "response, logged_in, expected",
    [
        (httpx.Response(404), False, LoginRequired),
        (httpx.Response(404), True, RepositoryNotFound),
        (httpx.Response(200, json={"private": True, "size": 1}), False, LoginRequired),
        (httpx.Response(200, json={"private": False, "size": 60 * 1024}), False, LimitExceeded),
        (httpx.Response(403), False, UpstreamFailed),
    ],
)
def test_github_check_errors(response, logged_in, expected):
    source = github(lambda request: response)
    with pytest.raises(expected):
        asyncio.run(source.check(Repository("owner", "repo"), logged_in))


def test_github_download_follows_redirect_and_stops_at_limit(tmp_path):
    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://codeload.github.com/zip"})
        return httpx.Response(200, content=b"x" * 100)

    asyncio.run(github(handler).download(Repository("o", "r"), tmp_path / "ok.zip"))
    assert (tmp_path / "ok.zip").stat().st_size == 100
    with pytest.raises(LimitExceeded):
        asyncio.run(github(handler, replace(Limits(), download_bytes=10)).download(Repository("o", "r"), tmp_path / "x"))


# API


@pytest.fixture
def api(tmp_path):
    service, workspace = make_service(tmp_path, limits=replace(Limits(), upload_bytes=1024 * 1024))
    workspace.create("left-by-killed-server")
    app.dependency_overrides[get_job_service] = lambda: service
    try:
        with TestClient(app) as client:
            yield client, workspace
    finally:
        app.dependency_overrides.clear()


def wait_for_end(client, job_id):
    for _ in range(200):
        body = client.get(f"/api/analyses/{job_id}").json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.01)
    raise AssertionError("작업이 끝나지 않음")


def test_restart_removes_leftover_folders(api):
    _, workspace = api
    assert workspace.job_ids() == []


def test_upload_flow(api):
    client, workspace = api
    response = client.post("/api/analyses/upload", files={"file": ("p.zip", make_zip({"a.py": "x"}))})
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"id", "status", "queuePosition", "step", "error", "result"}
    assert wait_for_end(client, body["id"])["error"] == NOT_READY
    assert workspace.job_ids() == []


def test_repository_flow_and_delete(api):
    client, workspace = api
    job_id = client.post("/api/analyses", json={"sourceUrl": URL}).json()["id"]
    assert wait_for_end(client, job_id)["status"] == "failed"
    assert client.delete(f"/api/analyses/{job_id}").status_code == 204
    assert client.get(f"/api/analyses/{job_id}").status_code == 404
    assert client.delete(f"/api/analyses/{job_id}").status_code == 404


@pytest.mark.parametrize(
    "files, status",
    [
        ({"file": ("p.zip", b"not a zip")}, 422),
        ({"file": ("p.zip", make_zip({"../x.py": "x"}))}, 422),
        ({"other": ("p.zip", make_zip({"a.py": "x"}))}, 422),
        ({"file": ("p.zip", b"x" * (1024 * 1024 + 1))}, 413),
    ],
)
def test_rejected_uploads_leave_nothing(api, files, status):
    client, workspace = api
    response = client.post("/api/analyses/upload", files=files)
    assert response.status_code == status
    assert isinstance(response.json()["detail"], str)
    assert workspace.job_ids() == []


def test_bad_url_and_unknown_job(api):
    client, _ = api
    assert client.post("/api/analyses", json={"sourceUrl": "https://example.com/a/b"}).status_code == 422
    assert client.get("/api/analyses/none").status_code == 404
