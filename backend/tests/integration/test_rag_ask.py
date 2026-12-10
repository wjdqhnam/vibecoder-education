"""질문 도우미: 보낸 코드 안의 줄을 근거로 든 설명만 답변으로 쓴다."""
import pytest
from fastapi.testclient import TestClient

from apps.rag.app.ask_service import GUESS_SYSTEM, SYSTEM, AskService
from apps.rag.app.ports.output import Answerer
from apps.rag.dependencies import get_ask_service
from apps.rag.domain import answer as rules
from main import app

BODY = {
    "question": "정원이 가득 차면 어떻게 되나요?",
    "path": ["join", "s2"],
    "note": {"from": 11, "to": 11, "title": "정원 확인", "body": "가득 차면 거절합니다."},
    "sources": [
        {"path": "app/join.py", "startLine": 10, "source": "def join():\n    if full():\n        raise Full()"},
        {"path": "app/errors.py", "startLine": 1, "source": "class Full(Exception):\n    pass"},
    ],
    "allowGuess": False,
    "candidates": [],
}
STEPS = [
    {"say": "정원을 먼저 확인합니다.", "source": 0, "from": 11, "to": 12},
    {"say": "가득 차면 예외를 던집니다.", "source": 1, "from": 1, "to": 2},
    {"say": "줄이 코드 밖입니다.", "source": 0, "from": 50, "to": 60},
    {"say": "일반적으로는 409를 돌려줍니다.", "source": -1, "from": 0, "to": 0},
]


class FakeAnswerer(Answerer):
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def ask(self, system, prompt, schema):
        self.calls.append((system, prompt))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def post(reply, body=BODY, service=None):
    answerer = FakeAnswerer(reply)
    made = service or AskService(answerer)
    app.dependency_overrides[get_ask_service] = lambda: made
    try:
        return TestClient(app).post("/api/ask", json=body), answerer
    finally:
        app.dependency_overrides.pop(get_ask_service, None)


def test_only_steps_with_lines_inside_the_sent_code_are_answered():
    response, answerer = post({"title": "정원 초과", "steps": STEPS, "yourTurn": ""})
    assert response.status_code == 200
    data = response.json()
    assert (data["status"], data["matchedQuestionId"]) == ("answered", None)
    assert data["answer"] == {
        "title": "정원 초과",
        "steps": [
            # 지금 보는 코드(첫 번째)를 가리킬 때만 강조할 줄을 준다
            {"say": "정원을 먼저 확인합니다.", "path": ["join", "s2"], "lines": [11, 12],
             "evidence": [{"path": "app/join.py", "startLine": 11, "endLine": 12}]},
            {"say": "가득 차면 예외를 던집니다.", "path": ["join", "s2"],
             "evidence": [{"path": "app/errors.py", "startLine": 1, "endLine": 2}]},
        ],
    }
    system, prompt = answerer.calls[0]
    assert system == SYSTEM and "11|     if full():" in prompt and "정원 확인: 가득 차면 거절합니다." in prompt


def test_no_evidence_unless_a_guess_is_allowed():
    loose = {"title": "추정", "steps": STEPS[2:], "yourTurn": "직접 설명해 보세요."}
    response, _ = post(loose)
    assert response.json() == {"status": "noEvidence", "answer": None, "matchedQuestionId": None}

    response, answerer = post(loose, {**BODY, "allowGuess": True})
    data = response.json()
    assert data["status"] == "guess" and answerer.calls[0][0] == GUESS_SYSTEM
    assert data["answer"]["yourTurn"] == "직접 설명해 보세요."
    assert all("evidence" not in step and "lines" not in step for step in data["answer"]["steps"])


def test_without_code_the_model_is_not_called():
    response, answerer = post({"title": "", "steps": [], "yourTurn": ""}, {**BODY, "sources": []})
    assert response.json()["status"] == "noEvidence" and answerer.calls == []


@pytest.mark.parametrize("reply", [{"steps": "x"}, {"title": "t", "steps": [{"say": 1}], "yourTurn": ""},
                                   rules.AnswerFailed("AI 호출에 실패했습니다.")])
def test_unusable_answer_is_a_502(reply):
    response, _ = post(reply)
    assert response.status_code == 502 and isinstance(response.json()["detail"], str)


def test_limits():
    response, answerer = post({}, {**BODY, "question": "가" * 501})
    assert response.status_code == 413 and answerer.calls == []
    service = AskService(FakeAnswerer({"title": "t", "steps": STEPS, "yourTurn": ""}), clock=lambda: 0.0)
    service._rate = rules.RateLimit(limit=1)
    assert post(None, service=service)[0].status_code == 200
    assert post(None, service=service)[0].status_code == 429
