"""모의 면접 판정: 인용문과 근거 줄, 맞힘 여부는 코드가 정한다."""
import pytest
from fastapi.testclient import TestClient

from apps.interview.app.evaluate_service import EvaluateService
from apps.interview.app.ports.output import Judge
from apps.interview.dependencies import get_evaluate_service
from apps.interview.domain import evaluation as rules
from main import app

ANSWER = "정원을 확인할 때 행 잠금을 걸어서 동시에 들어와도 한 명만 통과합니다. 트랜잭션은 안 썼어요."
BODY = {
    "question": "두 명이 동시에 참여를 누르면 어떻게 되나요?",
    "points": [{"label": "행 잠금", "why": "동시 요청"}, {"label": "트랜잭션", "why": "묶음 처리"},
               {"label": "재시도", "why": "실패 처리"}],
    "answer": ANSWER,
    "sources": [{"path": "app/join.py", "startLine": 10, "source": "def join():\n    lock()\n    save()"}],
}


def judged(first=None):
    return {
        "results": [
            first or {"verdict": "used", "quote": "행 잠금을  걸어서", "reason": "설명함",
                      "evidence": [{"source": 0, "from": 11, "to": 11}, {"source": 0, "from": 11, "to": 99},
                                   {"source": 5, "from": 1, "to": 1}]},
            {"verdict": "notUsed", "quote": "트랜잭션은 안 썼어요.", "reason": "안 썼다고 말함", "evidence": []},
            {"verdict": "mentioned", "quote": "", "reason": "말하지 않음", "evidence": []},
        ],
        "followUp": "실패한 요청은 어떻게 되나요?",
    }


class FakeJudge(Judge):
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    async def ask(self, system, prompt, schema):
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def post():
    def send(reply, body=BODY, service=None):
        judge = FakeJudge(reply)
        made = service or EvaluateService(judge)
        app.dependency_overrides[get_evaluate_service] = lambda: made
        try:
            return TestClient(app).post("/api/interview/evaluate", json=body), judge
        finally:
            app.dependency_overrides.pop(get_evaluate_service, None)
    return send


def test_verdicts_quotes_and_evidence_are_checked_by_code(post):
    response, judge = post(judged())
    assert response.status_code == 200
    data = response.json()
    used, denied, missing = data["results"]
    # 띄어쓰기가 달라도 답변에 있는 인용문이면 인정하고, 근거는 보낸 코드 안의 줄만 남긴다
    assert (used["verdict"], used["hit"], used["quote"]) == ("used", True, "행 잠금을  걸어서")
    assert used["evidence"] == [{"path": "app/join.py", "startLine": 11, "endLine": 11}]
    # 안 썼다고 말한 것은 짚은 것이 아니다
    assert (denied["verdict"], denied["hit"]) == ("notUsed", False)
    assert (missing["hit"], missing["quote"]) == (False, None)
    assert data["followUp"] == "실패한 요청은 어떻게 되나요?"
    assert "11|     lock()" in judge.prompts[0] and "1. 행 잠금" in judge.prompts[0]


def test_quote_that_is_not_in_the_answer_is_not_a_hit(post):
    invented = {"verdict": "used", "quote": "낙관적 잠금을 썼습니다", "reason": "설명함", "evidence": []}
    response, _ = post(judged(invented))
    assert response.json()["results"][0] == {
        "verdict": "used", "hit": False, "quote": None, "reason": "설명함", "evidence": [],
    }


def test_no_follow_up_when_every_point_is_hit(post):
    hit = {"verdict": "used", "quote": "행 잠금", "reason": "설명함", "evidence": []}
    reply = {"results": [hit, hit, hit], "followUp": "더 물을 것"}
    assert post(reply)[0].json()["followUp"] is None


@pytest.mark.parametrize("reply, status", [
    ({"results": [], "followUp": ""}, 502),  # 판정 수가 다름
    ({"results": [{"verdict": "maybe"}] * 3, "followUp": ""}, 502),
    (rules.JudgeFailed("AI 호출에 실패했습니다."), 502),
])
def test_unusable_judgement_is_a_502(post, reply, status):
    response, _ = post(reply)
    assert response.status_code == status and isinstance(response.json()["detail"], str)


def test_too_long_answer_is_rejected_without_calling_the_model(post):
    response, judge = post(judged(), {**BODY, "answer": "가" * 4001})
    assert response.status_code == 413 and judge.prompts == []


def test_too_many_requests_get_429(post):
    service = EvaluateService(FakeJudge(judged()), clock=lambda: 0.0)
    service._rate = rules.RateLimit(limit=1)
    assert post(judged(), service=service)[0].status_code == 200
    assert post(judged(), service=service)[0].status_code == 429
