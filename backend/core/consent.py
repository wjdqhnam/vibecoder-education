"""선택 동의와, 동의한 사용자의 질문·답변 원문 보관. 형식은 docs/specs/api.md.

기본은 꺼져 있다. 코드, 파일 경로, 저장소 이름은 넣지 않는다. 소유자는 사용자 id의 해시로만 적어
철회하거나 탈퇴할 때 그 사람의 원문을 지울 수 있게 한다.
"""
import hashlib
import json
import logging
import sqlite3
import time

from core import metrics

logger = logging.getLogger(__name__)
_MAX_CHARS = 4000


def _owner(user_id: str) -> str:
    return hashlib.sha256(user_id.encode("utf-8")).hexdigest()


def read(user_id: str) -> tuple[bool, bool]:
    """(질문·답변 보관, 학습 사용)."""
    with metrics.lock, metrics.connect() as connection:
        row = connection.execute(
            "SELECT keep_text, training FROM consents WHERE owner = ?", (_owner(user_id),)
        ).fetchone()
    return (bool(row[0]), bool(row[1])) if row else (False, False)


def write(user_id: str, keep_text: bool, training: bool) -> None:
    """보관을 끄면 그 사람의 원문을 바로 지운다. 학습 사용은 보관에 동의했을 때만 켤 수 있다."""
    training = training and keep_text
    owner = _owner(user_id)
    with metrics.lock, metrics.connect() as connection:
        connection.execute("INSERT OR REPLACE INTO consents VALUES (?, ?, ?, ?)", (owner, keep_text, training, time.time()))
        if not keep_text:
            connection.execute("DELETE FROM texts WHERE owner = ?", (owner,))


def forget(user_id: str) -> None:
    """탈퇴: 동의 기록과 원문을 모두 지운다."""
    owner = _owner(user_id)
    with metrics.lock, metrics.connect() as connection:
        connection.execute("DELETE FROM texts WHERE owner = ?", (owner,))
        connection.execute("DELETE FROM consents WHERE owner = ?", (owner,))


def keep(user_id: str | None, wanted: bool, kind: str, **texts: object) -> None:
    """사용자가 동의했고 이 프로젝트에서도 보관을 골랐을 때만 원문을 남긴다. 실패해도 예외를 내지 않는다."""
    if user_id is None or not wanted:
        return
    try:
        if not read(user_id)[0]:
            return
        body = json.dumps({key: str(value)[:_MAX_CHARS] for key, value in texts.items()}, ensure_ascii=False)
        with metrics.lock, metrics.connect() as connection:
            connection.execute("INSERT INTO texts VALUES (?, ?, ?, ?)", (_owner(user_id), time.time(), kind, body))
    except (sqlite3.Error, OSError) as error:
        logger.warning("consent keep failed error=%s", type(error).__name__)


def counts() -> dict[str, int]:
    """관리자 화면용 숫자. 원문은 돌려주지 않는다."""
    with metrics.lock, metrics.connect() as connection:
        keep_text, training = connection.execute(
            "SELECT COALESCE(SUM(keep_text), 0), COALESCE(SUM(training), 0) FROM consents"
        ).fetchone()
        stored = connection.execute("SELECT COUNT(*) FROM texts").fetchone()[0]
    return {"keepText": keep_text, "training": training, "texts": stored}
