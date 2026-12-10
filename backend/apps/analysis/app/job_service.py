"""분석 작업의 접수, 대기열, 실행, 삭제. 상태는 이 프로세스의 메모리에만 둔다."""
import asyncio
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import TypeVar
from uuid import uuid4

from apps.analysis.app.map_builder import MapBuilder
from apps.analysis.app.outline_builder import OutlineBuilder
from apps.analysis.app.ports.output import ArchiveExtractor, Recorder, RepositorySource, Workspace
from apps.analysis.domain.errors import AnalysisError, JobNotFound, LoginRequired, QueueFull
from apps.analysis.domain.job import Analysis, AnalysisSource, Collection, Job, parse_repository_url
from apps.analysis.domain.limits import MB, Limits
from apps.analysis.domain.map import MapNode
from apps.analysis.domain.outline import Outline
from apps.analysis.domain.rate_limit import RateLimit

logger = logging.getLogger(__name__)

# 지도 생성기를 끼우지 않은 설정에서는 이 안내로 끝난다.
NOT_READY = "저장소는 읽었지만 지도 생성은 아직 준비 중입니다."
TIMED_OUT = "분석 시간이 제한을 넘었습니다. 더 작은 저장소로 다시 시도해 주세요."
UNEXPECTED = "분석 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요."

ARCHIVE_NAME = "upload.zip"
SOURCE_DIR = "source"

Result = TypeVar("Result")

ADJUSTABLE = ("running_jobs", "queued_jobs", "analyses_per_client_hour", "analyses_total_hour")
_TAG = re.compile(r"[A-Za-z][A-Za-z0-9+#.]{1,19}")  # 기술 이름처럼 생긴 낱말만 남긴다
_FILE_NAME = re.compile(r"\.[a-z]{1,4}$")


def _bucket(value: int, steps: tuple[tuple[int, str], ...], last: str) -> str:
    """정확한 값 대신 구간만 남긴다."""
    return next((name for limit, name in steps if value <= limit), last)


def _files_bucket(count: int) -> str:
    return _bucket(count, ((20, "1-20"), (100, "21-100"), (500, "101-500")), "501-")


def _size_bucket(size: int) -> str:
    return _bucket(size, ((MB, "0-1MB"), (10 * MB, "1-10MB"), (50 * MB, "10-50MB")), "50MB-")


async def _in_thread(function: Callable[[], Result], stop: Event) -> Result:
    """취소되면 스레드가 멈춘 뒤에 돌아온다. 그래야 폴더를 지우는 동안 파일이 새로 생기지 않는다."""
    task = asyncio.ensure_future(asyncio.to_thread(function))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        stop.set()
        await asyncio.wait([task])
        task.exception()  # 중단 때문에 난 오류는 버린다
        raise


class JobService:
    def __init__(
        self,
        source: RepositorySource,
        extractor: ArchiveExtractor,
        outliner: OutlineBuilder,
        workspace: Workspace,
        limits: Limits,
        clock: Callable[[], float] = time.monotonic,
        mapper: MapBuilder | None = None,
        recorder: Recorder | None = None,
    ) -> None:
        self._mapper = mapper
        self._recorder = recorder
        self._source = source
        self._extractor = extractor
        self._outliner = outliner
        self._workspace = workspace
        self.limits = limits
        self._clock = clock
        self._rate = RateLimit(limits.analyses_per_client_hour, limits.analyses_total_hour)
        self._defaults = limits
        self._jobs: dict[str, Job] = {}
        self._reserved: set[str] = set()  # 접수 중이라 아직 id를 알려 주지 않은 작업
        self._waiting: list[str] = []
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def configure(self, changes: dict[str, int | None]) -> None:
        """관리자가 바꾼 한도를 적용한다. None이면 기본값으로 돌린다."""
        wanted = {
            name: value if value is not None and value > 0 else getattr(self._defaults, name)
            for name, value in changes.items() if name in ADJUSTABLE
        }
        if any(getattr(self.limits, name) != value for name, value in wanted.items()):
            self.limits = replace(self.limits, **wanted)
            self._rate.resize(self.limits.analyses_per_client_hour, self.limits.analyses_total_hour)
            self._start_next()

    # 접수

    async def submit_repository(
        self, url: str, logged_in: bool, client: str = "local", user: str | None = None, token: str | None = None
    ) -> Job:
        repository = parse_repository_url(url)
        self._rate.check(client, self._clock())
        self._check_capacity()
        private = await self._source.check(repository, logged_in, token)
        job_id = self._reserve()
        job = Job(id=job_id, source_name=repository.name, repository=repository)
        if private:  # 비공개 저장소의 작업과 결과는 요청한 본인에게만 보인다
            job.owner, job.token = user, token
        self._rate.record(client, self._clock())
        self._enqueue(job)
        return job

    def reserve_upload(self, client: str = "local") -> tuple[str, Path]:
        """업로드를 받기 전에 자리와 폴더를 잡는다. 끝나면 submit_upload나 discard를 부른다."""
        self._rate.check(client, self._clock())
        job_id = self._reserve()
        return job_id, self._workspace.create(job_id) / ARCHIVE_NAME

    async def submit_upload(self, job_id: str, name: str, client: str = "local") -> Job:
        folder = self._workspace.create(job_id)
        collection = await self._extract(folder, strip_root=False)
        job = Job(id=job_id, source_name=name, repository=None, collection=collection)
        self._rate.record(client, self._clock())
        self._enqueue(job)
        return job

    def discard(self, job_id: str) -> None:
        self._reserved.discard(job_id)
        self._workspace.remove(job_id)

    def _check_capacity(self) -> None:
        occupied = len(self._reserved) + len(self._waiting) + len(self._tasks)
        if occupied >= self.limits.running_jobs + self.limits.queued_jobs:
            raise QueueFull("지금은 대기 중인 분석이 많습니다. 몇 분 뒤에 다시 시도해 주세요.")

    def _reserve(self) -> str:
        self._check_capacity()
        job_id = uuid4().hex
        self._reserved.add(job_id)
        return job_id

    # 조회와 취소

    def get(self, job_id: str, user: str | None = None) -> Job:
        job = self._jobs.get(job_id)
        if job is None or (job.owner is not None and user is not None and job.owner != user):
            raise JobNotFound("분석 작업을 찾을 수 없습니다. 다시 분석을 요청해 주세요.")
        if job.owner is not None and user is None:
            raise LoginRequired("로그인이 필요합니다.")
        return job

    def queue_position(self, job_id: str) -> int | None:
        return self._waiting.index(job_id) + 1 if job_id in self._waiting else None

    async def cancel(self, job_id: str, user: str | None = None) -> None:
        job = self.get(job_id, user)
        if job.finished_at is None:
            self._record(job, "canceled")
        del self._jobs[job_id]
        if job_id in self._waiting:
            self._waiting.remove(job_id)
        task = self._tasks.get(job_id)
        if task:
            task.cancel()
            await asyncio.wait([task])
        self._workspace.remove(job_id)

    # 실행

    def _enqueue(self, job: Job) -> None:
        self._reserved.discard(job.id)
        self._jobs[job.id] = job
        job.queued_at = self._clock()
        self._waiting.append(job.id)
        if self._recorder:  # 대기열이 얼마나 차는지 본다
            self._recorder.record("queue", waiting=len(self._waiting) - 1 + len(self._tasks))
        self._start_next()

    def _start_next(self) -> None:
        while self._waiting and len(self._tasks) < self.limits.running_jobs:
            job = self._jobs[self._waiting.pop(0)]
            job.status = "running"
            job.started_at = self._clock()
            task = asyncio.create_task(self._run(job))
            self._tasks[job.id] = task
            task.add_done_callback(lambda _, job_id=job.id: self._finished(job_id))

    def _finished(self, job_id: str) -> None:
        self._tasks.pop(job_id, None)
        self._workspace.remove(job_id)  # 시작 전에 취소된 작업도 여기서 지워진다
        self._start_next()

    async def _run(self, job: Job) -> None:
        try:
            async with asyncio.timeout(self.limits.job_seconds):
                collection = await self._collect(job)
                logger.info("collected job=%s files=%d sources=%d", job.id, len(collection.files), collection.source_files)
                stop = Event()
                folder = self._workspace.create(job.id) / SOURCE_DIR
                outline = await _in_thread(lambda: self._outliner.build(folder, collection.files, stop), stop)
                job.step = 1
                self._profile(collection, outline)
                logger.info("outlined job=%s files=%d selected=%d", job.id, len(outline.files), len(outline.selected))
                if self._mapper is None:
                    self._fail(job, NOT_READY, "not_ready")
                    return
                await self._generate(job, self._mapper, folder, outline)
        except TimeoutError:
            self._fail(job, TIMED_OUT, "timeout")
        except AnalysisError as error:
            self._fail(job, str(error), type(error).__name__)
        except Exception as error:  # 메시지에 파일 내용이 섞일 수 있어 종류만 남긴다
            logger.error("failed job=%s error=%s", job.id, type(error).__name__)
            self._fail(job, UNEXPECTED, "unexpected")
        finally:
            self._workspace.remove(job.id)

    async def _generate(self, job: Job, mapper: MapBuilder, folder: Path, outline: Outline) -> None:
        def advance(step: int) -> None:
            job.step = step

        repository = job.repository
        name = repository.name if repository else job.source_name.removesuffix(".zip")
        root, interview = await mapper.build(folder, outline, name, on_step=advance)
        source = AnalysisSource(
            type="github" if repository else "zip",
            name=name if repository else job.source_name,
            url=f"https://github.com/{repository.owner}/{repository.name}" if repository else None,
            private=repository is None or job.owner is not None,
        )
        job.result = Analysis(id=job.id, created_at=datetime.now(UTC), source=source, map=root, interview=interview)
        job.status = "done"
        job.finished_at = self._clock()
        steps = [step for feature in root.children or () for step in feature.children or ()]
        self._record(
            job, "done", features=len(root.children or ()), steps=len(steps),
            proven=sum(1 for step in steps if not step.inferred),
            questions=len(root.questions) + sum(len(feature.questions) for feature in root.children or ()),
        )
        self._tags(root, job.collection.files if job.collection else ())

    async def _collect(self, job: Job) -> Collection:
        if job.repository is None:
            assert job.collection is not None  # zip은 접수할 때 이미 풀었다
            return job.collection
        folder = self._workspace.create(job.id)
        try:
            await self._source.download(job.repository, folder / ARCHIVE_NAME, job.token)
        finally:
            job.token = None  # 내려받은 뒤에는 들고 있지 않는다
        job.collection = await self._extract(folder, strip_root=True)
        return job.collection

    async def _extract(self, folder: Path, strip_root: bool) -> Collection:
        stop = Event()
        archive = folder / ARCHIVE_NAME
        collection = await _in_thread(
            lambda: self._extractor.extract(archive, folder / SOURCE_DIR, stop, strip_root), stop
        )
        archive.unlink(missing_ok=True)
        return collection

    def _fail(self, job: Job, message: str, reason: str) -> None:
        job.status = "failed"
        job.error = message
        job.finished_at = self._clock()
        self._record(job, "failed", reason=reason)

    def _record(self, job: Job, status: str, **props: object) -> None:
        """사용 지표. 저장소 이름, 경로, 코드는 넘기지 않고 개수와 구간만 넘긴다."""
        if self._recorder is None:
            return
        if job.started_at is not None:
            props["seconds"] = round(self._clock() - job.started_at, 1)
            if job.queued_at is not None:
                props["wait"] = round(job.started_at - job.queued_at, 1)
        if job.collection:
            props["files"] = _files_bucket(len(job.collection.files))
            props["size"] = _size_bucket(job.collection.total_bytes)
        self._recorder.record(
            "analysis", status=status, step=job.step, source="github" if job.repository else "zip",
            private=job.owner is not None, **props,
        )

    def _profile(self, collection: Collection, outline: Outline) -> None:
        """언어별 파일 수와, 전용 파서가 없는 확장자. 저장소와는 연결하지 않는다."""
        if self._recorder is None:
            return
        languages = Counter(file.language for file in outline.files)
        total = sum(languages.values()) or 1
        for language, count in languages.most_common(8):
            self._recorder.record("repo_lang", lang=language, files=count, share=round(count / total, 2))
        others = Counter(
            file.path.rsplit(".", 1)[-1].lower()
            for file in outline.files if file.language == "other" and "." in file.path.rsplit("/", 1)[-1]
        )
        for extension, count in others.most_common(20):
            self._recorder.record("repo_ext_other", ext=extension, files=count)

    def _tags(self, root: MapNode, files: tuple[str, ...]) -> None:
        """지도에 적힌 기술 이름. 파일 이름처럼 보이는 것은 뺀다."""
        if self._recorder is None:
            return
        names = {name.rsplit("/", 1)[-1].lower() for name in files}
        texts = [root.tech] + [part.tech for part in (root.architecture.parts if root.architecture else ())]
        found = {
            word for text in texts for word in re.split(r"[,()\s]+", text)
            if _TAG.fullmatch(word) and word.lower() not in names and not _FILE_NAME.search(word.lower())
        }
        for tag in sorted(found)[:12]:
            self._recorder.record("repo_tag", tag=tag)

    # 청소

    async def sweep(self) -> None:
        """오래 걸린 작업을 끊고, 주인 없는 폴더와 지난 결과를 지운다."""
        now = self._clock()
        for job_id, task in list(self._tasks.items()):
            job = self._jobs.get(job_id)
            if job and job.started_at is not None and now - job.started_at > self.limits.folder_seconds:
                task.cancel()
                await asyncio.wait([task])
                self._fail(job, TIMED_OUT, "timeout")
        for job in list(self._jobs.values()):
            if job.finished_at is not None and now - job.finished_at > self.limits.result_seconds:
                del self._jobs[job.id]
        alive = self._reserved | set(self._waiting) | set(self._tasks)
        for job_id in self._workspace.job_ids():
            if job_id not in alive:
                self._workspace.remove(job_id)

    def clear_leftovers(self) -> None:
        """서버가 시작할 때 이전 실행이 남긴 폴더를 지운다."""
        for job_id in self._workspace.job_ids():
            self._workspace.remove(job_id)

    async def shutdown(self) -> None:
        self._waiting.clear()
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)
        self.clear_leftovers()
