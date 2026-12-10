import logging
import os
import shutil
import stat
from pathlib import Path

from apps.analysis.app.ports.output import Workspace

logger = logging.getLogger(__name__)


def _retry_writable(function, path, _error) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


class TempWorkspace(Workspace):
    """작업마다 root 아래에 폴더 하나. 서버 프로세스가 하나라고 가정한다."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def create(self, job_id: str) -> Path:
        folder = self._root / job_id
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def remove(self, job_id: str) -> None:
        folder = self._root / job_id
        if not folder.exists():
            return
        try:
            shutil.rmtree(folder, onexc=_retry_writable)
        except OSError as error:  # 다음 청소 때 다시 지운다
            logger.warning("remove failed job=%s error=%s", job_id, type(error).__name__)

    def job_ids(self) -> list[str]:
        if not self._root.exists():
            return []
        return [path.name for path in self._root.iterdir() if path.is_dir()]
