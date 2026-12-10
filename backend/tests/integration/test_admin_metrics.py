"""사용 지표와 관리자 화면: 원문은 저장되지 않고, 관리자만 집계를 보고, 관리자가 한 일은 기록에 남는다."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from apps.admin.domain import summary as rules
from core import auth, consent, llm, metrics
from core.config import get_settings
from main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_USERS", "github:1, github:2")
    get_settings.cache_clear()
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()
    auth._sessions.clear()


def login(client, user_id):
    client.cookies.set(auth.SESSION_COOKIE, auth.open_session(user_id, "이름", "github", None))


# 저장

def test_record_keeps_only_numbers_and_short_codes():
    metrics.record(
        "ask", status="answer", ms=1200, ok=True, ratio=0.123456,
        question="로그인은 어떻게 동작해?", path="src/app/login.py", long="x" * 41, nested={"a": 1},
    )
    [(_, kind, props)] = metrics.events(1)
    assert kind == "ask"
    assert props == {"status": "answer", "ms": 1200, "ok": True, "ratio": 0.12}


def test_record_never_raises(tmp_path):
    metrics.use(tmp_path)  # 폴더라서 파일로 열 수 없다
    metrics.record("ask", status="answer")


def test_old_events_are_deleted_but_their_daily_counts_stay():
    with metrics.lock, metrics.connect() as connection:
        connection.execute("INSERT INTO events VALUES ('2020-01-01', 1.0, 'ask', '{}')")
        connection.execute("INSERT INTO events VALUES ('2020-01-01', 2.0, 'ask', '{}')")
    metrics.record("ask", status="answered")  # 기록할 때 하루에 한 번 청소한다
    assert [kind for _, kind, _ in metrics.events(1)] == ["ask"]
    assert ("2020-01-01", "ask", 2) in metrics.daily_counts(10_000)


# 화면 이벤트

def test_client_event_is_stored_without_extra_values(client):
    response = client.post("/api/events", json={"kind": "tour_end", "props": {"step": 4, "finished": False, "memo": "비밀"}})
    assert response.status_code == 204
    assert [(kind, props) for _, kind, props in metrics.events(1)] == [("tour_end", {"step": 4, "finished": False})]


@pytest.mark.parametrize("body", [
    {"kind": "analysis", "props": {"status": "done"}},  # 서버만 남기는 종류
    {"kind": "tour_step", "props": {"step": 999}},
    {"kind": "feedback", "props": {"target": "저장소 이름", "up": True}},
    {"kind": "interview_done", "props": {"items": 3, "hit": 9, "total": 6}},
    {"kind": "interview_item", "props": {"slot": 1, "points": 3, "hit": 2, "first": 3}},
])
def test_unknown_or_out_of_range_event_is_rejected(client, body):
    assert client.post("/api/events", json=body).status_code == 422
    assert metrics.events(1) == []


def test_feedback_drops_unknown_reason(client):
    client.post("/api/events", json={"kind": "feedback", "props": {"target": "ask", "up": False, "reason": "자유 입력"}})
    assert metrics.events(1)[0][2] == {"target": "ask", "up": False}


def test_events_are_rate_limited():
    limit = rules.RateLimit(limit=2, seconds=60)
    limit.take("a", 0)
    limit.take("a", 1)
    limit.take("b", 1)
    with pytest.raises(rules.RateLimited):
        limit.take("a", 2)
    limit.take("a", 61)


# 접근

def test_summary_requires_admin(client):
    assert client.get("/api/admin/summary").status_code == 401
    login(client, "github:9")
    for path in ("summary", "audits", "settings", "notes", "export.csv"):
        assert client.get(f"/api/admin/{path}").status_code == 403
    assert client.get("/api/me").json()["admin"] is False


def test_admin_must_log_in_again_after_a_long_session(client):
    session_id = auth.open_session("github:1", "이름", "github", None)
    session = auth._sessions[session_id]
    old = time.time() - auth.ADMIN_SESSION_SECONDS - 60 + auth.SESSION_SECONDS
    auth._sessions[session_id] = auth.Session(session.user_id, session.name, session.provider, None, old)
    client.cookies.set(auth.SESSION_COOKIE, session_id)
    assert client.get("/api/me").status_code == 200
    assert client.get("/api/admin/summary").status_code == 401


# 집계

def fill():
    for _ in range(5):
        metrics.record("analysis", status="done", step=4, source="github", private=False, seconds=120.0, wait=2.0,
                       files="21-100", size="0-1MB", features=5, steps=10, proven=8, questions=15)
        metrics.record("repo_lang", lang="python", files=30, share=0.75)
        metrics.record("repo_ext_other", ext="proto", files=2)
        metrics.record("repo_tag", tag="Flask")
        metrics.record("ask", status="noEvidence", topic="flow", guess=False, ms=5000)
        metrics.record("interview_item", slot=1, points=3, hit=3, first=2, dontknow=False, fallback=False, follow=True)
    metrics.record("analysis", status="failed", step=1, source="zip", private=False, reason="timeout", seconds=300.0)
    metrics.record("llm", label="trace", effort="low", retry=False, ok=True, status="ok", ms=4000, input=1_000_000,
                   output=200_000)
    metrics.record("llm", label="trace", effort="medium", retry=True, ok=False, status="refusal", ms=9000)
    metrics.record("evaluate", ok=True, ms=8000, points=3, hit=2, claimed=3)
    metrics.record("login", provider="github", ok=True)
    metrics.record("limit", reason="RateLimited")
    metrics.record("queue", waiting=4)
    metrics.record("visit", returning=True)
    metrics.record("visit", returning=False)


def test_admin_sees_summary_and_the_view_is_audited(client):
    fill()
    for kind, props in [("tour_start", {}), ("tour_end", {"step": 3, "finished": False}),
                        ("feedback", {"target": "ask", "up": False, "reason": "wrong"})]:
        client.post("/api/events", json={"kind": kind, "props": props})

    login(client, "github:2")
    assert client.get("/api/me").json()["admin"] is True
    data = client.get("/api/admin/summary", params={"days": 30}).json()

    assert data["days"] == 30
    assert data["overview"] == {"analyses": 6, "successRate": 0.833, "avgSeconds": 120.0, "cost": 0.2, "limits": 1,
                                "queueMax": 4}
    assert data["previous"]["analyses"] == 0
    analysis = data["analysis"]
    assert (analysis["total"], analysis["done"], analysis["failed"]) == (6, 5, 1)
    assert (analysis["p50Seconds"], analysis["p95Seconds"], analysis["avgWaitSeconds"]) == (120.0, 120.0, 2.0)
    assert analysis["provenShare"] == 0.8
    assert analysis["files"] == [{"bucket": "21-100", "count": 5}]
    # 표본이 5건보다 적은 항목은 이름을 감춘다
    assert analysis["failures"] == [{"reason": rules.HIDDEN, "count": 1}]
    assert data["repos"] == {
        "languages": [{"lang": "python", "repos": 5, "share": 0.75}],
        "tags": [{"tag": "Flask", "count": 5}],
        "unsupported": [{"ext": "proto", "repos": 5, "files": 10}],
    }
    assert data["llm"]["byLabel"] == [{
        "label": "trace", "calls": 2, "failed": 1, "retries": 1, "inputTokens": 1_000_000, "outputTokens": 200_000,
        "cost": 0.2, "avgMs": 6500.0,
    }]
    assert data["quality"]["quoteMatch"] == 0.667 and data["quality"]["provenShare"] == 0.8
    assert data["interview"]["items"] == [{"slot": 1, "answers": 5, "hitRate": 1.0, "level": "easy"}]
    assert data["interview"]["followUps"] == 5 and data["interview"]["followUpGain"] == 0.333
    assert data["ask"]["topics"] == [{"topic": "flow", "count": 5, "noEvidence": 5}]
    assert data["journey"]["returnRate"] == 0.5 and data["journey"]["tourStarts"] == 1
    assert data["operations"]["queueMax"] == 4
    assert data["consents"] == {"keepText": 0, "training": 0, "texts": 0}
    assert any("성공률" in warning for warning in data["warnings"])
    assert any("인용 일치율" in warning for warning in data["warnings"])

    audits = client.get("/api/admin/audits").json()
    assert [(row["actor"], row["action"]) for row in audits] == [("github:2", "audit:view"), ("github:2", "summary:30")]


def test_summary_compares_with_the_period_before():
    old = [("2026-01-01", "analysis", {"status": "done", "seconds": 100.0})]
    new = [("2026-01-08", "analysis", {"status": "failed", "reason": "timeout"})]
    data = rules.summarize(new, 7, old)
    assert data["overview"]["successRate"] == 0.0 and data["previous"]["successRate"] == 1.0


def test_unknown_period_falls_back(client):
    login(client, "github:1")
    assert client.get("/api/admin/summary", params={"days": 5000}).json()["days"] == 7


def test_export_has_only_counts_and_is_audited(client):
    fill()
    login(client, "github:1")
    response = client.get("/api/admin/export.csv", params={"days": 7})
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().split("\n")
    assert lines[0] == "day,kind,count"
    assert any(line.endswith(",analysis,6") for line in lines)
    assert metrics.audits(1)[0][2] == "export:csv:7"


# 설정과 기록

def test_setting_change_needs_another_owner_to_approve(client):
    login(client, "github:1")
    put = client.put("/api/admin/settings", json={"name": "admins", "value": "github:7"}).json()
    assert put == {"values": {}, "canEdit": True, "needsApproval": True,
                   "pending": [{"name": "admins", "value": "github:7", "actor": "github:1"}]}
    assert client.put("/api/admin/settings", json={"name": "running_jobs", "value": 99}).status_code == 422
    assert client.put("/api/admin/settings", json={"name": "llm_api_key", "value": 1}).status_code == 422
    assert client.put("/api/admin/settings", json={"name": "admins", "value": "아무 글자"}).status_code == 422
    assert metrics.audits(1)[0][1:] == ("github:1", "setting:request:admins=github:7")
    # 올린 사람은 승인하지 못하고, 승인 전에는 반영되지 않는다
    assert client.post("/api/admin/settings/admins/approve").status_code == 409
    assert auth.is_admin("github:7") is False

    login(client, "github:2")
    approved = client.post("/api/admin/settings/admins/approve").json()
    assert (approved["values"], approved["pending"]) == ({"admins": "github:7"}, [])
    assert metrics.audits(1)[0][1:] == ("github:2", "setting:approve:admins=github:7")
    assert client.post("/api/admin/settings/admins/approve").status_code == 409

    client.put("/api/admin/settings", json={"name": "running_jobs", "value": 1})
    assert client.delete("/api/admin/settings/running_jobs/pending").json()["pending"] == []
    assert metrics.audits(1)[0][2] == "setting:reject:running_jobs=1"

    login(client, "github:7")  # 화면에서 추가한 관리자는 볼 수만 있다
    assert client.get("/api/admin/settings").json()["canEdit"] is False
    assert client.put("/api/admin/settings", json={"name": "running_jobs", "value": 1}).status_code == 403
    assert client.post("/api/admin/settings/running_jobs/approve").status_code == 403


def test_single_owner_changes_settings_at_once(client, monkeypatch):
    monkeypatch.setenv("ADMIN_USERS", "github:1")
    get_settings.cache_clear()
    login(client, "github:1")
    put = client.put("/api/admin/settings", json={"name": "daily_cost_limit", "value": 2.5}).json()
    assert put == {"values": {"daily_cost_limit": "2.5"}, "canEdit": True, "needsApproval": False, "pending": []}
    assert metrics.audits(1)[0][2] == "setting:daily_cost_limit=2.5"


def test_notes_are_added_finished_and_audited(client):
    login(client, "github:1")
    assert client.post("/api/admin/notes", json={"area": "모름", "text": "x"}).status_code == 422
    [note] = client.post("/api/admin/notes", json={"area": "parser", "text": "proto 파서 추가 검토"}).json()
    assert (note["area"], note["text"], note["done"], note["actor"]) == ("parser", "proto 파서 추가 검토", False, "github:1")
    assert client.patch(f"/api/admin/notes/{note['id']}", json={"done": True}).json()[0]["done"] is True
    assert client.patch("/api/admin/notes/999", json={"done": True}).status_code == 404
    assert [action for _, _, action in metrics.audits(2)] == [f"note:done:{note['id']}", "note:add:parser"]


def test_daily_cost_limit_stops_llm_calls(monkeypatch):
    class Fake(llm.Llm):
        async def generate(self, call):
            return llm.Result({}, 1_000_000, 1_000_000)  # 한 번에 0.6달러

    measured = llm.Measured(Fake())
    call = llm.Call("s", "p", {}, "low", label="ask")
    metrics.set_setting("daily_cost_limit", "0.5")
    asyncio.run(measured.generate(call))
    metrics.use(metrics._path)  # 잠깐 기억해 둔 값을 비운다
    with pytest.raises(llm.LlmError) as error:
        asyncio.run(measured.generate(call))
    assert error.value.code == "cost_limit"
    kinds = [(kind, props.get("reason") or props.get("status")) for _, kind, props in metrics.events(1)]
    assert kinds == [("llm", "ok"), ("limit", "DailyCost")]


# 선택 동의

def test_consent_is_off_by_default_and_withdrawal_deletes_texts(client):
    assert client.get("/api/me/consent").status_code == 401
    login(client, "github:5")
    assert client.get("/api/me/consent").json() == {"keepText": False, "training": False}

    consent.keep("github:5", True, "ask", question="질문", answer="답")
    assert consent.counts()["texts"] == 0  # 동의하기 전에는 남지 않는다

    # 학습 사용은 보관에 동의했을 때만 켜진다
    assert client.put("/api/me/consent", json={"keepText": False, "training": True}).json()["training"] is False
    assert client.put("/api/me/consent", json={"keepText": True, "training": True}).json() == {
        "keepText": True, "training": True,
    }
    consent.keep("github:5", True, "ask", question="질문", answer="답")
    consent.keep("github:5", False, "ask", question="이 프로젝트는 보관 안 함", answer="답")
    consent.keep(None, True, "ask", question="로그인 안 함", answer="답")
    assert consent.counts() == {"keepText": 1, "training": 1, "texts": 1}
    with metrics.lock, metrics.connect() as connection:
        [(owner,)] = connection.execute("SELECT owner FROM texts").fetchall()
    assert "github" not in owner  # 사용자 id를 그대로 적지 않는다

    client.put("/api/me/consent", json={"keepText": False, "training": False})
    assert consent.counts() == {"keepText": 0, "training": 0, "texts": 0}


def test_leaving_deletes_consent_and_texts(client):
    login(client, "github:5")
    client.put("/api/me/consent", json={"keepText": True, "training": False})
    consent.keep("github:5", True, "evaluate", question="질문", answer="답", result="행 잠금=used")
    assert client.delete("/api/me").status_code == 204
    assert consent.counts() == {"keepText": 0, "training": 0, "texts": 0}
    assert consent.read("github:5") == (False, False)


def test_kept_texts_are_deleted_after_a_year(client):
    login(client, "github:5")
    client.put("/api/me/consent", json={"keepText": True, "training": False})
    consent.keep("github:5", True, "ask", question="질문", answer="답")
    with metrics.lock, metrics.connect() as connection:
        connection.execute("UPDATE texts SET at = ?", (time.time() - (metrics.TEXT_DAYS + 1) * 86400,))
    consent.keep("github:5", True, "ask", question="새 질문", answer="답")
    metrics.use(metrics._path)  # 하루에 한 번 하는 청소를 다시 하게 한다
    metrics.record("ask", status="answered")
    assert consent.counts()["texts"] == 1
