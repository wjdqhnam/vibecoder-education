"""사용 지표의 공통 접점. 숫자와 짧은 코드만 SQLite 파일에 남긴다.

계정, 저장소 이름과 경로, 코드, 질문과 답변 원문, IP는 저장하지 않는다. 그래서 값은 숫자, 참/거짓,
짧은 코드 문자열만 받는다. 기록에 실패해도 서비스는 계속 돌아야 하므로 record는 예외를 내지 않는다.
"""
import json
import logging
import re
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

from core.config import get_settings

logger = logging.getLogger(__name__)

EVENT_DAYS = 90  # 원시 이벤트 보관 기간
AUDIT_DAYS = 365
TEXT_DAYS = 365  # 동의를 받아 보관한 질문·답변
_CODE = re.compile(r"[A-Za-z0-9_.:\-]{1,40}")  # 문장이 아니라 코드만 통과한다
_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
_MAX_PROPS = 12

lock = Lock()
_path: Path | None = None
_swept_day = ""
_cache: dict[str, tuple[float, object]] = {}  # 설정과 오늘 비용을 잠깐 기억한다
_CACHE_SECONDS = 5.0


def use(path: Path | None) -> None:
    """저장 파일을 바꾼다. 테스트에서 쓴다."""
    global _path, _swept_day
    _path, _swept_day = path, ""
    _cache.clear()


def _file() -> Path:
    if _path is not None:
        return _path
    configured = get_settings().metrics_db
    return Path(configured) if configured else Path(__file__).resolve().parents[1] / "data" / "metrics.sqlite3"


def connect() -> sqlite3.Connection:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.execute("CREATE TABLE IF NOT EXISTS events (day TEXT, at REAL, kind TEXT, props TEXT)")
    connection.execute("CREATE INDEX IF NOT EXISTS events_day ON events (day)")
    connection.execute("CREATE TABLE IF NOT EXISTS audits (day TEXT, at REAL, actor TEXT, action TEXT)")
    # 보관 기간이 지난 이벤트는 지우기 전에 날짜별 개수만 여기에 남긴다
    connection.execute("CREATE TABLE IF NOT EXISTS daily (day TEXT, kind TEXT, count INTEGER, PRIMARY KEY (day, kind))")
    connection.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, at REAL, area TEXT, text TEXT, done INTEGER, actor TEXT)"
    )
    connection.execute("CREATE TABLE IF NOT EXISTS consents (owner TEXT PRIMARY KEY, keep_text INTEGER, training INTEGER, at REAL)")
    connection.execute("CREATE TABLE IF NOT EXISTS texts (owner TEXT, at REAL, kind TEXT, body TEXT)")
    connection.execute("CREATE INDEX IF NOT EXISTS texts_owner ON texts (owner)")
    return connection


def _day(offset: int = 0) -> str:
    return (datetime.now(UTC) - timedelta(days=offset)).strftime("%Y-%m-%d")


def clean(props: dict[str, object]) -> dict[str, object]:
    """저장해도 되는 값만 남긴다."""
    kept: dict[str, object] = {}
    for key, value in props.items():
        if len(kept) == _MAX_PROPS or not _NAME.fullmatch(key):
            continue
        if isinstance(value, bool) or (isinstance(value, int) and abs(value) < 10**12):
            kept[key] = value
        elif isinstance(value, float) and abs(value) < 10**12:
            kept[key] = round(value, 2)
        elif isinstance(value, str) and _CODE.fullmatch(value):
            kept[key] = value
    return kept


def _sweep(connection: sqlite3.Connection) -> None:
    global _swept_day
    today = _day()
    if _swept_day != today:  # 하루에 한 번 보관 기간이 지난 것을 지운다
        connection.execute(
            "INSERT OR REPLACE INTO daily SELECT day, kind, COUNT(*) FROM events WHERE day < ? GROUP BY day, kind",
            (_day(EVENT_DAYS),),
        )
        connection.execute("DELETE FROM events WHERE day < ?", (_day(EVENT_DAYS),))
        connection.execute("DELETE FROM audits WHERE day < ?", (_day(AUDIT_DAYS),))
        connection.execute("DELETE FROM texts WHERE at < ?", (time.time() - TEXT_DAYS * 86400,))
        _swept_day = today


def record(kind: str, **props: object) -> None:
    if not _NAME.fullmatch(kind):
        return
    try:
        with lock, connect() as connection:
            _sweep(connection)
            connection.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?)", (_day(), time.time(), kind, json.dumps(clean(props)))
            )
    except (sqlite3.Error, OSError) as error:
        logger.warning("metrics record failed error=%s", type(error).__name__)


def events(days: int, skip: int = 0) -> list[tuple[str, str, dict[str, object]]]:
    """최근 days일의 (날짜, 종류, 값). skip을 주면 그만큼 앞선 기간이다."""
    with lock, connect() as connection:
        rows = connection.execute(
            "SELECT day, kind, props FROM events WHERE day >= ? AND day <= ? ORDER BY at",
            (_day(skip + max(days, 1) - 1), _day(skip)),
        ).fetchall()
    return [(day, kind, json.loads(props)) for day, kind, props in rows]


def audit(actor: str, action: str) -> None:
    """관리자가 한 일을 남긴다."""
    try:
        with lock, connect() as connection:
            connection.execute("INSERT INTO audits VALUES (?, ?, ?, ?)", (_day(), time.time(), actor, action))
    except (sqlite3.Error, OSError) as error:
        logger.warning("metrics audit failed error=%s", type(error).__name__)


def audits(limit: int = 100) -> list[tuple[float, str, str]]:
    with lock, connect() as connection:
        return connection.execute("SELECT at, actor, action FROM audits ORDER BY at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()


# 관리자가 바꾸는 값과 남기는 기록

def setting(name: str) -> str | None:
    """관리자가 바꾼 값. 없으면 None. 요청마다 읽으므로 잠깐 기억해 둔다."""
    cached = _cache.get("settings")
    if cached is None or time.monotonic() - cached[0] > _CACHE_SECONDS:
        try:
            with lock, connect() as connection:
                values = dict(connection.execute("SELECT name, value FROM settings").fetchall())
        except (sqlite3.Error, OSError):
            values = {}
        cached = (time.monotonic(), values)
        _cache["settings"] = cached
    return cached[1].get(name)  # type: ignore[union-attr]


def settings() -> dict[str, str]:
    setting("")
    return dict(_cache["settings"][1])  # type: ignore[call-overload]


def set_setting(name: str, value: str) -> None:
    with lock, connect() as connection:
        connection.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))
    _cache.clear()


def delete_setting(name: str) -> None:
    with lock, connect() as connection:
        connection.execute("DELETE FROM settings WHERE name = ?", (name,))
    _cache.clear()


def cost_today() -> float:
    """오늘 LLM에 쓴 금액(달러, 추정). 토큰 수에 설정의 단가를 곱한다."""
    cached = _cache.get("cost")
    if cached is not None and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return cached[1]  # type: ignore[return-value]
    config = get_settings()
    total = 0.0
    try:
        for _, kind, props in events(1):
            if kind == "llm":
                total += (props.get("input") or 0) * config.llm_input_price / 1_000_000
                total += (props.get("output") or 0) * config.llm_output_price / 1_000_000
    except (sqlite3.Error, OSError):
        pass
    _cache["cost"] = (time.monotonic(), total)
    return total


def add_note(actor: str, area: str, text: str) -> None:
    with lock, connect() as connection:
        connection.execute(
            "INSERT INTO notes (at, area, text, done, actor) VALUES (?, ?, ?, 0, ?)", (time.time(), area, text, actor)
        )


def set_note_done(note_id: int, done: bool) -> bool:
    with lock, connect() as connection:
        return connection.execute("UPDATE notes SET done = ? WHERE id = ?", (int(done), note_id)).rowcount > 0


def notes() -> list[tuple[int, float, str, str, bool, str]]:
    with lock, connect() as connection:
        rows = connection.execute("SELECT id, at, area, text, done, actor FROM notes ORDER BY done, at DESC LIMIT 200")
        return [(i, at, area, text, bool(done), actor) for i, at, area, text, done, actor in rows.fetchall()]


def daily_counts(days: int) -> list[tuple[str, str, int]]:
    """내보내기용: 날짜와 종류별 개수. 지운 이벤트의 개수도 포함한다."""
    with lock, connect() as connection:
        return connection.execute(
            "SELECT day, kind, SUM(count) FROM ("
            " SELECT day, kind, COUNT(*) AS count FROM events GROUP BY day, kind"
            " UNION ALL SELECT day, kind, count FROM daily"
            ") WHERE day >= ? GROUP BY day, kind ORDER BY day, kind",
            (_day(max(days, 1) - 1),),
        ).fetchall()
