"use client";

import { track } from "@/lib/track";
import { Thumbs } from "../feedback/Thumbs";
import { useEffect, useMemo, useRef, useState } from "react";
import { items as exampleItems, judge, realItems } from "@/lib/mock/interview";
import { api } from "@/lib/api";
import type { EvaluateRequest, EvaluateResponse, InterviewItem, Source } from "@/lib/types";
import { createRecognition, narrate } from "@/lib/speech";

// reasons: 서버가 판정한 이유. next: 서버가 고른 꼬리 질문
// fallback: 서버가 답하지 못해 낱말로 판정함. followed: 꼬리 질문에 답함
type Result = { said: string; first: boolean[]; hit: boolean[]; reasons?: string[]; next?: string | null; fallback?: boolean; followed?: boolean };

const WAIT_MS = 15000;
type Phase = "intro" | "answer" | "feedback" | "report";

const clock = (s: number) => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

export function Interview({
  active,
  go,
  real,
  sourcesFor,
  store,
}: {
  active: boolean;
  go: (path: string[]) => void;
  /** 실제 분석 결과의 면접 항목. 예시 프로젝트면 null */
  real: InterviewItem[] | null;
  /** 판정에 함께 보낼, 그 질문이 있는 기능의 코드 */
  sourcesFor: (path: string[]) => Source[];
  /** 질문과 답변을 보관해도 된다고 사용자가 골랐는지 (선택 동의) */
  store: boolean;
}) {
  const items = useMemo(() => (real ? realItems(real) : exampleItems), [real]);
  const [phase, setPhase] = useState<Phase>("intro");
  const [count, setCount] = useState(Math.min(3, items.length));
  const [index, setIndex] = useState(0);
  const [draft, setDraft] = useState("");
  const [follow, setFollow] = useState<string | null>(null);
  const [results, setResults] = useState<Result[]>([]);
  const [muted, setMuted] = useState(false);
  const [listening, setListening] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [message, setMessage] = useState("");
  const [replay, setReplay] = useState(0);
  const [judging, setJudging] = useState(false);
  const recognition = useRef<ReturnType<typeof createRecognition>>(null);
  const wanted = useRef(false);
  const hush = useRef<() => void>(() => {});

  const item = items[index];
  const result = results[index];
  const missing = result ? item.points.filter((_, i) => !result.hit[i]) : [];

  /* 면접관이 말하는 문장 */
  const line =
    phase === "answer"
      ? (follow ?? item.q.q)
      : phase === "feedback" && result
        ? missing.length === 0
          ? "좋습니다. 핵심을 모두 짚었어요."
          : "핵심 " + missing.length + "가지가 빠졌습니다. " + missing[0].label + " 부분을 더 듣고 싶어요."
        : "";

  useEffect(() => {
    if (!active || !line) return;
    hush.current = narrate(line, muted, () => {});
    return () => hush.current();
  }, [active, line, muted, replay]);

  useEffect(() => {
    if (!active || phase !== "answer") return;
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [active, phase]);

  function stopMic() {
    wanted.current = false;
    const r = recognition.current;
    recognition.current = null;
    if (r) {
      r.onresult = () => {};
      r.onend = () => {};
      r.abort();
    }
    setListening(false);
  }

  useEffect(() => {
    if (!active) stopMic();
    return stopMic;
  }, [active]);

  /* 말이 잠시 끊겨 인식이 끝나도, 사용자가 멈추기 전까지는 이어서 듣는다. */
  function startMic(base: string) {
    const r = createRecognition();
    if (!r) {
      setMessage("이 브라우저는 음성 인식을 지원하지 않습니다. Chrome이나 Edge를 쓰거나 글로 답하세요.");
      return;
    }
    hush.current();
    let heard = base;
    r.lang = "ko-KR";
    r.continuous = true;
    r.interimResults = true;
    r.onresult = (e) => {
      const now = Array.from(e.results, (x) => x[0].transcript).join(" ");
      heard = (base + " " + now).trim();
      setDraft(heard);
    };
    r.onerror = (e) => {
      if (e.error === "aborted" || e.error === "no-speech") return;
      wanted.current = false;
      setMessage(
        e.error === "not-allowed"
          ? "마이크 권한이 꺼져 있습니다. 주소창에서 허용하거나 글로 답하세요."
          : "음성 인식이 중단됐습니다. 다시 켜거나 글로 답하세요."
      );
    };
    r.onend = () => {
      if (wanted.current) startMic(heard);
      else setListening(false);
    };
    recognition.current = r;
    wanted.current = true;
    try {
      r.start();
      setListening(true);
      setMessage("");
    } catch {
      wanted.current = false;
      setListening(false);
      setMessage("마이크를 시작하지 못했습니다. 글로 답하세요.");
    }
  }

  /** 사용 지표: 한 질문을 마칠 때 짚은 핵심 수만 보낸다. 질문과 답변 내용은 보내지 않는다 */
  function leave() {
    if (!real || !result) return;
    track("interview_item", {
      slot: index + 1,
      points: item.points.length,
      hit: result.hit.filter(Boolean).length,
      first: result.first.filter(Boolean).length,
      dontknow: !result.said,
      fallback: !!result.fallback,
      follow: !!result.followed,
    });
  }

  function report() {
    // 사용 지표: 실제 분석 결과로 본 면접의 짚은 핵심 수만 보낸다
    if (real)
      track("interview_done", {
        items: count,
        hit: results.reduce((n, r) => n + r.hit.filter(Boolean).length, 0),
        total: items.slice(0, count).reduce((n, x) => n + x.points.length, 0),
      });
    setPhase("report");
  }

  function ask(i: number) {
    stopMic();
    setIndex(i);
    setDraft("");
    setFollow(null);
    setSeconds(0);
    setMessage("");
    setPhase("answer");
  }

  function begin() {
    setResults([]);
    ask(0);
  }

  /** 서버에 뜻으로 판정을 맡긴다. 오류이거나 15초 안에 답이 없으면 null. */
  async function evaluate(said: string): Promise<EvaluateResponse | null> {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), WAIT_MS);
    const body: EvaluateRequest = {
      question: item.q.q,
      points: item.points.map((p) => ({ label: p.label, why: p.why })),
      answer: said.slice(0, 4000),
      sources: sourcesFor(item.path),
      store,
    };
    try {
      const reply = await api<EvaluateResponse>("/api/interview/evaluate", {
        method: "POST",
        body: JSON.stringify(body),
        signal: stop.signal,
      });
      return Array.isArray(reply?.results) && reply.results.length === item.points.length ? reply : null;
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  async function submit(text: string) {
    stopMic();
    const said = [follow ? result?.said : "", text.trim()].filter(Boolean).join(" ");
    // 예시 프로젝트와 빈 답변은 서버에 묻지 않고 단어로 판정한다
    let reply: EvaluateResponse | null = null;
    if (real && said) {
      setJudging(true);
      reply = await evaluate(said);
      setJudging(false);
    }
    const hit = reply ? reply.results.map((r) => r.hit) : judge(item, said);
    setResults((all) => {
      const next = [...all];
      next[index] = {
        said,
        hit,
        first: follow ? all[index].first : hit,
        reasons: reply?.results.map((r) => r.reason),
        next: reply?.followUp,
        fallback: !!real && !!said && !reply,
        followed: !!follow,
      };
      return next;
    });
    setPhase("feedback");
  }

  function followUp() {
    setFollow(result?.next || missing[0].follow);
    setDraft("");
    setSeconds(0);
    setPhase("answer");
  }

  const sound = (
    <button className="link" aria-pressed={muted} onClick={() => setMuted(!muted)}>
      {muted ? "소리 켜기" : "소리 끄기"}
    </button>
  );

  if (phase === "intro")
    return (
      <article className="interview">
        <h1>면접관 모드</h1>
        <p>면접관이 이 프로젝트에 대해 묻습니다. 말이나 글로 답하면 빠진 핵심을 짚고 꼬리 질문을 던집니다.</p>
        <fieldset>
          <legend>질문 수</legend>
          {[...new Set([Math.min(3, items.length), items.length])].map((n) => (
            <label key={n}>
              <input type="radio" name="count" checked={count === n} onChange={() => setCount(n)} />
              {n}개
            </label>
          ))}
        </fieldset>
        <div className="actions">
          <button className="primary" onClick={begin}>면접 시작</button>
          {sound}
        </div>
        <p className="disclaimer">
          {real
            ? "AI가 답변을 읽고 핵심을 짚었는지 판정합니다. 답변은 서버에 저장되지 않습니다. AI가 답하지 못하면 핵심 단어가 들어 있는지로 판정합니다."
            : "시연판은 AI가 답변을 이해하는 것이 아니라, 핵심 단어가 들어 있는지로 판정합니다."}{" "}
          음성 인식은 브라우저 제공사의 서버를 거칠 수 있습니다.
        </p>
      </article>
    );

  if (phase === "report") {
    const total = items.slice(0, count).reduce((n, x) => n + x.points.length, 0);
    const got = results.reduce((n, r) => n + r.hit.filter(Boolean).length, 0);
    return (
      <article className="interview">
        <h1>면접 결과</h1>
        <p className="total">
          핵심 {total}개 중 <b>{got}개</b>를 짚었습니다.
        </p>
        <ol className="report">
          {items.slice(0, count).map((x, i) => {
            const r = results[i];
            const before = r.first.filter(Boolean).length;
            const after = r.hit.filter(Boolean).length;
            const lacks = x.points.filter((_, j) => !r.hit[j]);
            return (
              <li key={x.q.id} data-full={lacks.length === 0}>
                <h3>{x.q.q}</h3>
                <p>
                  {x.points.length}개 중 {after}개
                  {after > before && " (꼬리 질문 전에는 " + before + "개)"}
                </p>
                {lacks.length > 0 && <p className="lacks">빠진 핵심: {lacks.map((p) => p.label).join(", ")}</p>}
                <button className="link" onClick={() => go(x.path)}>{x.where} 화면에서 다시 보기</button>
              </li>
            );
          })}
        </ol>
        <button className="primary" onClick={() => setPhase("intro")}>다시 면접 보기</button>
      </article>
    );
  }

  return (
    <article className="interview">
      <div className="status">
        <span>
          질문 {index + 1} / {count}
        </span>
        {phase === "answer" && <span>답변 시간 {clock(seconds)}</span>}
        {sound}
        <button className="link" onClick={() => { stopMic(); setPhase("intro"); }}>면접 그만두기</button>
      </div>

      <section className="interviewer">
        <b>{follow && phase === "answer" ? "꼬리 질문" : "면접관"}</b>
        <h1 aria-live="polite">{phase === "answer" ? line : item.q.q}</h1>
        {phase === "feedback" && <p>{line}</p>}
        <button className="replay" onClick={() => { stopMic(); setReplay((n) => n + 1); }}>다시 듣기</button>
      </section>

      {phase === "answer" ? (
        <section className="reply">
          <button
            className="mic"
            data-on={listening}
            onClick={() => (listening ? stopMic() : startMic(draft))}
          >
            {listening ? "듣는 중, 누르면 마이크 끄기" : "마이크 켜고 답하기"}
          </button>
          {message && <p className="a-message" role="status">{message}</p>}
          <label htmlFor="answer">내 답변</label>
          <textarea
            id="answer"
            rows={5}
            value={draft}
            readOnly={listening || judging}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="말한 내용이 여기에 적힙니다. 직접 써도 됩니다."
          />
          <div className="actions">
            <button className="primary" disabled={!draft.trim() || judging} onClick={() => submit(draft)}>
              {judging ? "답변을 확인하는 중" : "답변 마치기"}
            </button>
            <button className="link" disabled={judging} onClick={() => submit("")}>모르겠어요</button>
          </div>
          {judging && <p className="a-message" role="status">AI가 답변을 읽고 있어요. 15초 안에 끝납니다.</p>}
          {!real && (
            <div className="samples">
              <span>시연용 예시 답변 넣기</span>
              <button onClick={() => { stopMic(); setDraft(item.q.weak); }}>아쉬운 답변</button>
              <button onClick={() => { stopMic(); setDraft(item.q.strong); }}>좋은 답변</button>
            </div>
          )}
        </section>
      ) : (
        result && (
          <section className="feedback">
            <h2>
              핵심 {item.points.length}개 중 {item.points.length - missing.length}개를 짚었어요
            </h2>
            <ul>
              {item.points.map((p, i) => (
                <li key={p.label} data-hit={result.hit[i]}>
                  <b>
                    {result.hit[i] ? "짚음" : "빠짐"}: {p.label}
                  </b>
                  <p>{p.why}</p>
                  {result.reasons?.[i] && <p>{result.reasons[i]}</p>}
                </li>
              ))}
            </ul>
            <p className="said">
              <b>내 답변</b> {result.said || "답하지 않았습니다."}
            </p>
            <details key={item.q.id}>
              <summary>납득되는 답변 보기</summary>
              <p>{item.q.strong}</p>
            </details>
            {real && <Thumbs key={item.q.id + (follow ? "-follow" : "")} target="evaluate" />}
            <div className="actions">
              {missing.length > 0 && !follow && <button className="primary" onClick={followUp}>꼬리 질문에 답하기</button>}
              <button
                className={missing.length > 0 && !follow ? "link" : "primary"}
                onClick={() => { leave(); if (index + 1 < count) ask(index + 1); else report(); }}
              >
                {index + 1 < count ? "다음 질문" : "결과 보기"}
              </button>
            </div>
          </section>
        )
      )}
    </article>
  );
}
