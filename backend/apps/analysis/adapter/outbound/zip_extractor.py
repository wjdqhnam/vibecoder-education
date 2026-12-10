"""zip을 파일 하나씩 풀면서 한도와 경로를 검사한다. 압축 파일은 믿을 수 없는 입력이다."""
import stat
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from threading import Event

from apps.analysis.app.ports.output import ArchiveExtractor
from apps.analysis.domain import files
from apps.analysis.domain.errors import InvalidSource, LimitExceeded
from apps.analysis.domain.job import Collection
from apps.analysis.domain.limits import MB, Limits

_CHUNK = 64 * 1024
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_TOO_BIG = "압축을 푼 크기가 {}MB를 넘습니다. node_modules와 빌드 결과를 빼고 다시 압축해 주세요."
_BROKEN = "zip 파일을 열 수 없습니다. 깨지지 않았는지, 암호가 걸려 있지 않은지 확인해 주세요."


def _safe_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or (path.parts and path.parts[0].endswith(":")):
        raise InvalidSource("zip 안에 폴더 밖을 가리키는 경로가 있어 열 수 없습니다.")
    return path


def _writable(path: PurePosixPath) -> bool:
    return not any(
        ":" in part or part.endswith((".", " ")) or part.split(".")[0].lower() in _WINDOWS_RESERVED
        for part in path.parts
    )


class ZipExtractor(ArchiveExtractor):
    def __init__(self, limits: Limits) -> None:
        self._limits = limits

    def extract(self, archive: Path, destination: Path, stop: Event, strip_root: bool) -> Collection:
        try:
            with zipfile.ZipFile(archive) as zipped:
                return self._extract(zipped, destination, stop, strip_root)
        except (zipfile.BadZipFile, zlib.error, NotImplementedError, EOFError, RuntimeError) as error:
            raise InvalidSource(_BROKEN) from error

    def _extract(self, zipped: zipfile.ZipFile, destination: Path, stop: Event, strip_root: bool) -> Collection:
        limits = self._limits
        members = self._members(zipped, strip_root)

        if len(members) > limits.total_files:
            raise LimitExceeded(f"파일이 {limits.total_files}개를 넘습니다. 필요 없는 폴더를 빼고 다시 올려 주세요.")
        declared = sum(info.file_size for info, _ in members)
        compressed = sum(info.compress_size for info, _ in members)
        if declared > limits.unzipped_bytes:
            raise LimitExceeded(_TOO_BIG.format(limits.unzipped_bytes // MB))
        if declared > limits.ratio_check_from and declared > compressed * limits.compression_ratio:
            raise LimitExceeded(f"압축률이 {limits.compression_ratio}배를 넘어 열 수 없습니다.")

        written: list[str] = []
        sources = 0
        size = 0
        destination.mkdir(parents=True, exist_ok=True)
        for info, path in members:
            if stop.is_set():
                break
            if info.file_size > limits.file_bytes or files.is_excluded(path) or not _writable(path):
                continue
            # 선언한 크기보다 많이 풀리면 zipfile이 CRC 오류를 낸다
            with zipped.open(info) as member:
                data = b"".join(iter(lambda: member.read(_CHUNK), b""))
            text = files.decode(data)
            if text is None:
                continue
            target = destination.joinpath(*path.parts)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(files.mask_secrets(text), encoding="utf-8", newline="")
            except OSError:  # 너무 긴 경로, 같은 이름의 파일과 폴더 등
                continue
            written.append(path.as_posix())
            size += len(data)
            sources += files.is_source(path)
            if sources > limits.source_files:
                raise LimitExceeded(f"소스 파일이 {limits.source_files}개를 넘습니다. 분석할 폴더만 압축해 올려 주세요.")

        if not sources:
            raise InvalidSource("분석할 코드 파일이 없습니다.")
        return Collection(files=tuple(sorted(set(written))), source_files=sources, total_bytes=size)

    def _members(self, zipped: zipfile.ZipFile, strip_root: bool) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
        """폴더, 심볼릭 링크, 제외 폴더를 뺀 파일 목록."""
        members = []
        for info in zipped.infolist():
            if info.is_dir():
                continue
            path = _safe_path(info.filename)
            if stat.S_ISLNK(info.external_attr >> 16):
                continue
            if strip_root:  # GitHub zip은 맨 위에 "소유자-저장소-커밋" 폴더가 있다
                path = PurePosixPath(*path.parts[1:])
            if not path.parts or files.is_vendor(path):
                continue
            if info.flag_bits & 0x1:
                raise InvalidSource(_BROKEN)
            members.append((info, path))
        return members
