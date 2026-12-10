"use client";

import { useEffect, useState } from "react";
import { track } from "@/lib/track";

const DONE = "vibe-tour-done";
const REPLAY = "vibe-tour-replay";

type TourStep = {
  title: string;
  body: string;
  /** 앞에서부터 보아 처음 찾은 곳을 강조한다. */
  target: string[];
  /** 사용자가 이 단계를 해냈는지 화면 상태로 판단한다. */
  done: () => boolean;
  /** 길을 벗어났을 때 돌아갈 주소 */
  home: string;
};

const has = (selector: string) => !!document.querySelector(selector);
const at = (prefix: string) => window.location.hash.startsWith(prefix);

const STEPS: TourStep[] = [
  {
    title: "예시 프로젝트 열기",
    body: "“예시 프로젝트로 둘러보기”를 누르세요. 내 프로젝트는 한 바퀴 둘러본 뒤 로그인하면 분석할 수 있습니다.",
    target: [".start .example-link"],
    done: () => at("#/map"),
    home: "",
  },
  {
    title: "큰 구조 둘러보기",
    body: "서비스가 네 영역으로 나뉘어 있습니다. API 블록을 눌러 한 단계 내려가세요.",
    target: ['.block[data-id="api"]'],
    done: () => at("#/map/api"),
    home: "#/map",
  },
  {
    title: "코드까지 내려가기",
    body: "“모임 참여” 블록을 눌러 실제 코드를 여세요.",
    target: ['.block[data-id="join"]'],
    done: () => at("#/map/api/join"),
    home: "#/map/api",
  },
  {
    title: "코드 해설 읽기",
    body: "오른쪽의 “격리 수준” 해설을 누르면 해당 줄이 강조됩니다.",
    target: [".notes li:nth-child(4)"],
    done: () => has('.notes li:nth-child(4) button[aria-expanded="true"]'),
    home: "#/map/api/join",
  },
  {
    title: "질문 도우미 열기",
    body: "화면 오른쪽 아래 “말로 물어보기”를 누르세요.",
    target: [".ask-open"],
    done: () => has(".assistant"),
    home: "#/map/api/join",
  },
  {
    title: "음성으로 질문하기",
    body: "마이크를 켜고 “두 명이 동시에 누르면 어떻게 돼?”라고 말해 보세요. 마이크가 어려우면 예시 질문 버튼을 눌러도 됩니다.",
    target: [".assistant .mic", ".ask-open"],
    done: () => has(".assistant .controls"),
    home: "#/map/api/join",
  },
  {
    title: "답변 받아 보기",
    body: "설명에 맞춰 코드와 그림이 바뀝니다. 끝까지 듣거나 “다음”을 눌러 마지막까지 가세요.",
    target: [".assistant .controls", ".ask-open"],
    done: () => has(".assistant .your-turn") || lastStep(),
    home: "#/map/api/join",
  },
  {
    title: "면접관 모드로 가기",
    body: "이번에는 답할 차례입니다. 상단의 “면접관 모드”를 누르세요.",
    target: ['header a[href="#/interview"]'],
    done: () => at("#/interview"),
    home: "#/map/api/join",
  },
  {
    title: "면접 시작하기",
    body: "질문 수를 고르고 “면접 시작”을 누르세요.",
    target: [".interview .actions .primary"],
    done: () => has(".interview .reply, .interview .feedback"),
    home: "#/interview",
  },
  {
    title: "질문에 답하기",
    body: "마이크나 글로 답한 뒤 “답변 마치기”를 누르세요. 막막하면 아래의 시연용 예시 답변을 넣어도 됩니다.",
    target: [".interview .reply"],
    done: () => has(".interview .feedback"),
    home: "#/interview",
  },
  {
    title: "피드백 확인하기",
    body: "짚은 핵심과 빠진 핵심이 보입니다. 꼬리 질문에도 도전할 수 있습니다. 다 봤으면 튜토리얼을 마치세요.",
    target: [".interview .feedback ul"],
    done: () => false,
    home: "#/interview",
  },
];

function lastStep() {
  const [now, total] = (document.querySelector(".assistant .controls span")?.textContent ?? "").split("/").map(Number);
  return total > 0 && now === total;
}

/** 튜토리얼을 처음부터 다시 연다. 화면 상태를 비우려고 새로 불러온다. */
export function replayTour() {
  sessionStorage.setItem(REPLAY, "1");
  window.location.hash = "";
  window.location.reload();
}

export function Tour() {
  /** null: 안 보임, -1: 환영 화면, STEPS.length: 완료 */
  const [index, setIndex] = useState<number | null>(null);
  const [away, setAway] = useState(false);

  useEffect(() => {
    if (sessionStorage.getItem(REPLAY)) {
      sessionStorage.removeItem(REPLAY);
      setIndex(0);
    } else if (!localStorage.getItem(DONE)) setIndex(-1);
  }, []);

  const step = index !== null ? STEPS[index] : undefined;

  // 사용 지표: 몇 단계에서 그만두는지 본다
  useEffect(() => {
    if (index === null || index < 0) return;
    if (index === 0) track("tour_start", {});
    if (index < STEPS.length) track("tour_step", { step: index + 1 });
    else track("tour_end", { step: STEPS.length, finished: true });
  }, [index]);

  useEffect(() => {
    if (!step || index === null) return;
    let marked: Element | null = null;
    const unmark = () => marked?.removeAttribute("data-tour");
    const tick = () => {
      if (step.done()) {
        setIndex(index + 1);
        return;
      }
      const found = step.target.map((s) => document.querySelector(s)).find((e) => e && e.getClientRects().length) ?? null;
      setAway(!found);
      if (found !== marked) {
        unmark();
        marked = found;
        found?.setAttribute("data-tour", "");
        found?.scrollIntoView({ block: window.innerWidth <= 900 ? "start" : "center", behavior: "smooth" });
      }
    };
    const timer = setInterval(tick, 300);
    tick();
    return () => {
      clearInterval(timer);
      unmark();
    };
  }, [step, index]);

  useEffect(() => {
    document.body.toggleAttribute("data-touring", !!step);
    return () => document.body.removeAttribute("data-touring");
  }, [step]);

  function finish() {
    if (index !== null && index >= 0 && index < STEPS.length) track("tour_end", { step: index + 1, finished: false });
    localStorage.setItem(DONE, "1");
    setIndex(null);
  }

  if (index === null) return null;

  if (index === -1)
    return (
      <div className="welcome">
        <div role="dialog" aria-modal="true" aria-labelledby="welcome-title">
          <h2 id="welcome-title">처음이시네요. 한 바퀴 둘러볼까요?</h2>
          <p>3분 정도면 아래 흐름을 직접 해 볼 수 있습니다.</p>
          <ol>
            <li>프로젝트 구조를 코드까지 둘러보기</li>
            <li>음성으로 질문하고 그림과 함께 답변 받기</li>
            <li>면접관의 질문에 답하고 피드백 받기</li>
          </ol>
          <div className="actions">
            <button className="primary" autoFocus onClick={() => { window.location.hash = ""; setIndex(0); }}>
              튜토리얼 시작
            </button>
            <button className="link" onClick={finish}>건너뛰기</button>
          </div>
        </div>
      </div>
    );

  if (!step) {
    // 로그인 여부는 App이 body에 적어 둔다
    const guest = !document.body.hasAttribute("data-signed-in");
    return (
      <aside className="tour" aria-live="polite">
        <h2>한 바퀴를 마쳤습니다</h2>
        <p>
          {guest
            ? "둘러보고, 묻고, 답해 봤습니다. 이제 로그인하고 내 프로젝트로 해 보세요."
            : "둘러보고, 묻고, 답해 봤습니다. “면접 전 요약”에서 아직 준비 안 된 질문을 확인해 보세요."}
        </p>
        <div className="actions">
          {guest ? (
            <button className="primary" onClick={() => { finish(); window.location.hash = "#/login"; }}>
              로그인하고 내 프로젝트 분석하기
            </button>
          ) : (
            <button className="primary" onClick={() => { finish(); window.location.hash = "#/summary"; }}>
              면접 전 요약 보기
            </button>
          )}
          <button className="link" onClick={finish}>닫기</button>
        </div>
      </aside>
    );
  }

  const last = index === STEPS.length - 1;
  return (
    <aside className="tour" aria-live="polite">
      <div className="tour-bar">
        <i style={{ width: ((index + 1) / STEPS.length) * 100 + "%" }} />
      </div>
      <small>
        {STEPS.length}단계 중 {index + 1}단계
      </small>
      <h2>{step.title}</h2>
      <p>{step.body}</p>
      <div className="actions">
        {last ? (
          <button className="primary" onClick={() => setIndex(index + 1)}>튜토리얼 마치기</button>
        ) : (
          <>
            {away && step.home !== window.location.hash && (
              <button className="primary" onClick={() => (window.location.hash = step.home)}>이 단계 화면으로 가기</button>
            )}
            <button className="link" onClick={() => setIndex(index + 1)}>이 단계 넘기기</button>
          </>
        )}
        <button className="link quit" onClick={finish}>그만 보기</button>
      </div>
    </aside>
  );
}
