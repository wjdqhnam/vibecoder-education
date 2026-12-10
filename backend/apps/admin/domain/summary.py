"""사용 지표의 규칙: 화면이 보낼 수 있는 이벤트와 관리자 화면의 집계. 원문은 다루지 않는다."""
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

Event = tuple[str, str, Mapping[str, Any]]  # (날짜, 종류, 값)

PERIODS = (7, 30, 90)
FEEDBACK_TARGETS = ("ask", "evaluate")
FEEDBACK_REASONS = ("wrong", "vague", "hard", "slow", "other")
NOTE_AREAS = ("limits", "parser", "effort", "quality", "interview", "ask")
MIN_SAMPLES = 5  # 표본이 이보다 적은 세부 항목은 합쳐서만 보여 준다
HIDDEN = "5건 미만 합계"
REQUESTS_PER_MINUTE = 120
NOTE_CHARS = 300

# 관리자가 바꿀 수 있는 값: 이름 -> (최소, 최대). 0은 "기본값으로"를 뜻한다
SETTINGS = {
    "running_jobs": (0, 10),
    "queued_jobs": (0, 100),
    "analyses_per_client_hour": (0, 100),
    "analyses_total_hour": (0, 1000),
    "daily_cost_limit": (0, 1000),  # 달러. 0이면 상한 없음
}
_USER_ID = re.compile(r"[a-z]+:[A-Za-z0-9_.\-]{1,40}")

# 경고 기준. 명세의 목표값에서 가져왔다
ANALYSIS_TARGET_SECONDS = 180  # 분석 3분 목표
ANSWER_NEAR_LIMIT_MS = 12_000  # 화면은 15초를 기다린다
PROVEN_TARGET = 0.8
QUOTE_TARGET = 0.9
SUCCESS_TARGET = 0.9
EASY, HARD = 0.8, 0.3


class InvalidEvent(Exception):
    pass


class InvalidSetting(Exception):
    """메시지는 관리자에게 그대로 보여 주는 문장이다."""


class RateLimited(Exception):
    pass


def _number(props: Mapping[str, Any], key: str, low: int, high: int) -> int:
    value = props.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise InvalidEvent(f"{key} 값이 범위를 벗어났습니다.")
    return value


def client_event(kind: str, props: Mapping[str, Any]) -> dict[str, Any]:
    """화면이 보낸 이벤트에서 정해 둔 값만 꺼낸다. 모르는 종류와 값은 거부한다."""
    if kind in ("tour_start", "example_open", "pdf_export", "result_load"):
        return {}
    if kind == "visit":
        return {"returning": props.get("returning") is True}
    if kind == "tour_step":
        return {"step": _number(props, "step", 1, 30)}
    if kind == "tour_end":
        return {"step": _number(props, "step", 1, 30), "finished": props.get("finished") is True}
    if kind == "interview_done":
        total = _number(props, "total", 1, 100)
        return {"items": _number(props, "items", 1, 20), "hit": _number(props, "hit", 0, total), "total": total}
    if kind == "interview_item":
        points = _number(props, "points", 1, 10)
        hit = _number(props, "hit", 0, points)
        return {
            "slot": _number(props, "slot", 1, 20), "points": points, "hit": hit,
            "first": _number(props, "first", 0, hit),
            **{key: props.get(key) is True for key in ("dontknow", "fallback", "follow")},
        }
    if kind == "feedback":
        if props.get("target") not in FEEDBACK_TARGETS:
            raise InvalidEvent("target 값이 다릅니다.")
        kept = {"target": props["target"], "up": props.get("up") is True}
        if props.get("reason") in FEEDBACK_REASONS:
            kept["reason"] = props["reason"]
        return kept
    raise InvalidEvent("모르는 이벤트입니다.")


def setting(name: str, value: Any) -> str:
    """저장할 문자열로 바꾼다. 범위를 벗어나면 거부한다."""
    if name == "admins":
        names = [part.strip() for part in str(value).split(",") if part.strip()]
        if len(names) > 20 or not all(_USER_ID.fullmatch(part) for part in names):
            raise InvalidSetting("관리자는 github:12345 같은 사용자 id를 쉼표로 구분해 20명까지 적습니다.")
        return ",".join(names)
    if name not in SETTINGS:
        raise InvalidSetting("바꿀 수 없는 값입니다.")
    low, high = SETTINGS[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise InvalidSetting(f"{low}에서 {high} 사이의 숫자를 넣어 주세요.")
    return str(value if name == "daily_cost_limit" else int(value))


def note(area: str, text: str) -> str:
    text = " ".join(text.split())
    if area not in NOTE_AREAS or not text or len(text) > NOTE_CHARS:
        raise InvalidSetting(f"기록은 {NOTE_CHARS}자 안으로 적어 주세요.")
    return text


class RateLimit:
    """화면 이벤트를 너무 많이 보내는 클라이언트를 막는다."""

    def __init__(self, limit: int = REQUESTS_PER_MINUTE, seconds: float = 60.0) -> None:
        self._limit, self._seconds = limit, seconds
        self._taken: dict[str, list[float]] = {}

    def take(self, client: str, now: float) -> None:
        recent = [at for at in self._taken.get(client, []) if now - at < self._seconds]
        if len(recent) >= self._limit:
            raise RateLimited("요청이 너무 많습니다.")
        recent.append(now)
        self._taken[client] = recent


def _avg(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _percentile(values: Sequence[float], share: float) -> float | None:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))] if ordered else None


def _share(part: float, whole: float) -> float | None:
    return round(part / whole, 3) if whole else None


def _num(props: Mapping[str, Any], key: str) -> float:
    value = props.get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _top(counter: Counter[Any], name: str, limit: int = 20) -> list[dict[str, Any]]:
    """많은 순서. 표본이 적은 항목은 이름을 감추고 합쳐서 보여 준다."""
    shown = [{name: key, "count": count} for key, count in counter.most_common(limit) if count >= MIN_SAMPLES]
    hidden = sum(counter.values()) - sum(row["count"] for row in shown)
    return shown + ([{name: HIDDEN, "count": hidden}] if hidden else [])


def _count(rows: Iterable[Mapping[str, Any]], key: str) -> Counter[Any]:
    return Counter(str(props[key]) for props in rows if key in props)


def _cost(rows: Iterable[Mapping[str, Any]], prices: tuple[float, float]) -> float:
    return round(sum(_num(p, "input") * prices[0] + _num(p, "output") * prices[1] for p in rows) / 1_000_000, 4)


def _llm_rows(rows: Sequence[Mapping[str, Any]], key: str, prices: tuple[float, float]) -> list[dict[str, Any]]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for props in rows:
        groups[str(props.get(key) or "other")].append(props)
    return [
        {key: name, "calls": len(group), "failed": sum(1 for p in group if p.get("ok") is not True),
         "retries": sum(1 for p in group if p.get("retry") is True),
         "inputTokens": int(sum(_num(p, "input") for p in group)),
         "outputTokens": int(sum(_num(p, "output") for p in group)),
         "cost": _cost(group, prices), "avgMs": _avg([_num(p, "ms") for p in group])}
        for name, group in sorted(groups.items(), key=lambda item: -len(item[1]))
    ]


def _overview(by_kind: Mapping[str, list[Mapping[str, Any]]], prices: tuple[float, float]) -> dict[str, Any]:
    analyses = by_kind["analysis"]
    done = [p for p in analyses if p.get("status") == "done"]
    return {
        "analyses": len(analyses),
        "successRate": _share(len(done), len(analyses)),
        "avgSeconds": _avg([_num(p, "seconds") for p in done]),
        "cost": _cost(by_kind["llm"], prices),
        "limits": len(by_kind["limit"]),
        "queueMax": int(max((_num(p, "waiting") for p in by_kind["queue"]), default=0)),
    }


def _group(events: Iterable[Event]) -> tuple[dict[str, list[Mapping[str, Any]]], dict[str, dict[str, list[Mapping[str, Any]]]]]:
    by_kind: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    daily: dict[str, dict[str, list[Mapping[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for day, kind, props in events:
        by_kind[kind].append(props)
        daily[day][kind].append(props)
    return by_kind, daily


def summarize(
    events: Iterable[Event], days: int, previous: Iterable[Event] = (), prices: tuple[float, float] = (0.0, 0.0),
) -> dict[str, Any]:
    by_kind, daily = _group(events)

    analyses = by_kind["analysis"]
    done = [p for p in analyses if p.get("status") == "done"]
    failed = [p for p in analyses if p.get("status") == "failed"]
    seconds = [_num(p, "seconds") for p in done]
    steps = sum(_num(p, "steps") for p in done)
    proven = _share(sum(_num(p, "proven") for p in done), steps)

    languages: dict[str, list[float]] = defaultdict(list)
    for props in by_kind["repo_lang"]:
        languages[str(props.get("lang"))].append(_num(props, "share"))
    unsupported: dict[str, list[float]] = defaultdict(list)
    for props in by_kind["repo_ext_other"]:
        unsupported[str(props.get("ext"))].append(_num(props, "files"))

    calls = by_kind["llm"]
    evaluations = by_kind["evaluate"]
    judged = [p for p in evaluations if p.get("ok") is True]
    quote_match = _share(sum(_num(p, "hit") for p in judged), sum(_num(p, "claimed") for p in judged))
    sessions = by_kind["interview_done"]
    items = by_kind["interview_item"]
    followed = [p for p in items if p.get("follow") is True]
    slots: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for props in items:
        slots[int(_num(props, "slot"))].append(props)

    asks = by_kind["ask"]
    answered = [p for p in asks if p.get("status") != "error"]
    topics = Counter(str(p.get("topic") or "other") for p in answered)
    feedback = []
    for target in FEEDBACK_TARGETS:
        rows = [p for p in by_kind["feedback"] if p.get("target") == target]
        feedback.append({
            "target": target,
            "up": sum(1 for p in rows if p.get("up") is True),
            "down": sum(1 for p in rows if p.get("up") is not True),
            "reasons": _top(_count(rows, "reason"), "reason"),
        })
    ends = by_kind["tour_end"]
    logins = by_kind["login"]
    visits = by_kind["visit"]
    errors = Counter(str(p.get("reason")) for p in failed)
    errors.update(str(p.get("reason")) for kind in ("ask", "evaluate") for p in by_kind[kind] if "reason" in p)

    success = _share(len(done), len(analyses))
    p95 = _percentile(seconds, 0.95)
    ask_ms = _avg([_num(p, "ms") for p in answered])
    warnings = []
    if len(analyses) >= MIN_SAMPLES and success is not None and success < SUCCESS_TARGET:
        warnings.append(f"분석 성공률이 {round(success * 100)}%로 목표 {round(SUCCESS_TARGET * 100)}%보다 낮습니다.")
    if p95 is not None and p95 > ANALYSIS_TARGET_SECONDS:
        warnings.append(f"분석 시간의 95번째 값이 {round(p95)}초로 3분 목표를 넘습니다.")
    if proven is not None and proven < PROVEN_TARGET:
        warnings.append(f"근거가 확인된 단계가 {round(proven * 100)}%로 기준 {round(PROVEN_TARGET * 100)}%보다 낮습니다.")
    if quote_match is not None and quote_match < QUOTE_TARGET:
        warnings.append(f"면접 판정의 인용 일치율이 {round(quote_match * 100)}%로 기준 {round(QUOTE_TARGET * 100)}%보다 낮습니다.")
    if ask_ms is not None and ask_ms > ANSWER_NEAR_LIMIT_MS:
        warnings.append(f"질문 도우미 평균 응답이 {ask_ms / 1000:.1f}초로 제한(14초)에 가깝습니다.")

    return {
        "days": days,
        "minSamples": MIN_SAMPLES,
        "warnings": warnings,
        "overview": _overview(by_kind, prices),
        "previous": _overview(_group(previous)[0], prices),
        "daily": [
            {"day": day, "analyses": len(kinds["analysis"]), "logins": len(kinds["login"]), "asks": len(kinds["ask"]),
             "evaluations": len(kinds["evaluate"]), "tours": len(kinds["tour_start"]),
             "cost": _cost(kinds["llm"], prices)}
            for day, kinds in sorted(daily.items())
        ],
        "analysis": {
            "total": len(analyses),
            "done": len(done),
            "failed": len(failed),
            "canceled": sum(1 for p in analyses if p.get("status") == "canceled"),
            "avgSeconds": _avg(seconds),
            "p50Seconds": _percentile(seconds, 0.5),
            "p95Seconds": p95,
            "avgWaitSeconds": _avg([_num(p, "wait") for p in analyses if "wait" in p]),
            "github": sum(1 for p in analyses if p.get("source") == "github"),
            "zip": sum(1 for p in analyses if p.get("source") == "zip"),
            "private": sum(1 for p in analyses if p.get("private") is True),
            "failedSteps": _top(_count(failed, "step"), "step"),
            "failures": _top(_count(failed, "reason"), "reason"),
            "files": _top(_count(analyses, "files"), "bucket"),
            "sizes": _top(_count(analyses, "size"), "bucket"),
            "avgFeatures": _avg([_num(p, "features") for p in done]),
            "avgQuestions": _avg([_num(p, "questions") for p in done]),
            "provenShare": proven,
        },
        "repos": {
            "languages": sorted(
                ({"lang": name, "repos": len(shares), "share": round(sum(shares) / len(shares), 2)}
                 for name, shares in languages.items() if len(shares) >= MIN_SAMPLES),
                key=lambda row: -row["repos"],
            ),
            "tags": [row for row in _top(_count(by_kind["repo_tag"], "tag"), "tag") if row["tag"] != HIDDEN],
            "unsupported": sorted(
                ({"ext": ext, "repos": len(files), "files": int(sum(files))}
                 for ext, files in unsupported.items() if len(files) >= MIN_SAMPLES),
                key=lambda row: (-row["repos"], -row["files"]),
            )[:20],
        },
        "llm": {
            "calls": len(calls),
            "failed": sum(1 for p in calls if p.get("ok") is not True),
            "retries": sum(1 for p in calls if p.get("retry") is True),
            "inputTokens": int(sum(_num(p, "input") for p in calls)),
            "outputTokens": int(sum(_num(p, "output") for p in calls)),
            "cost": _cost(calls, prices),
            "avgMs": _avg([_num(p, "ms") for p in calls]),
            "byLabel": _llm_rows(calls, "label", prices),
            "byEffort": _llm_rows(calls, "effort", prices),
            "statuses": _top(_count(calls, "status"), "status"),
        },
        "quality": {
            "quoteMatch": quote_match,
            "provenShare": proven,
            "guessShare": _share(sum(1 for p in answered if p.get("status") == "guess"), len(answered)),
            "refusals": _top(_count([p for p in calls if p.get("ok") is not True], "status"), "status"),
        },
        "interview": {
            "evaluations": len(evaluations),
            "failed": len(evaluations) - len(judged),
            "avgMs": _avg([_num(p, "ms") for p in judged]),
            "hitRate": _share(sum(_num(p, "hit") for p in judged), sum(_num(p, "points") for p in judged)),
            "sessions": len(sessions),
            "sessionHitRate": _share(sum(_num(p, "hit") for p in sessions), sum(_num(p, "total") for p in sessions)),
            "fallbackRate": _share(sum(1 for p in items if p.get("fallback") is True), len(items)),
            "dontKnowRate": _share(sum(1 for p in items if p.get("dontknow") is True), len(items)),
            "followUps": len(followed),
            # 꼬리 질문에 답한 뒤 더 짚은 핵심의 비율
            "followUpGain": _share(
                sum(_num(p, "hit") - _num(p, "first") for p in followed), sum(_num(p, "points") for p in followed)
            ),
            "items": [
                {"slot": slot, "answers": len(rows), "hitRate": rate,
                 "level": "easy" if rate is not None and rate >= EASY else "hard" if rate is not None and rate <= HARD else ""}
                for slot, rows in sorted(slots.items()) if len(rows) >= MIN_SAMPLES
                for rate in [_share(sum(_num(p, "hit") for p in rows), sum(_num(p, "points") for p in rows))]
            ],
        },
        "ask": {
            "total": len(asks),
            "avgMs": ask_ms,
            "byStatus": _top(_count(asks, "status"), "status"),
            "topics": [
                {"topic": topic, "count": count,
                 "noEvidence": sum(1 for p in answered if (p.get("topic") or "other") == topic and p.get("status") == "noEvidence")}
                for topic, count in topics.most_common() if count >= MIN_SAMPLES
            ],
        },
        "feedback": feedback,
        "journey": {
            "tourStarts": len(by_kind["tour_start"]),
            "tourFinished": sum(1 for p in ends if p.get("finished") is True),
            "tourExits": _top(Counter(f"{int(_num(p, 'step'))}단계" for p in ends if p.get("finished") is not True), "step"),
            "exampleOpens": len(by_kind["example_open"]),
            "logins": sum(1 for p in logins if p.get("ok") is True),
            "loginFailures": sum(1 for p in logins if p.get("ok") is not True),
            "pdfExports": len(by_kind["pdf_export"]),
            "resultLoads": len(by_kind["result_load"]),
            "visits": len(visits),
            "returnRate": _share(sum(1 for p in visits if p.get("returning") is True), len(visits)),
        },
        "operations": {
            "limits": _top(_count(by_kind["limit"], "reason"), "reason"),
            "queueMax": int(max((_num(p, "waiting") for p in by_kind["queue"]), default=0)),
            "errors": _top(errors, "reason"),
        },
    }
