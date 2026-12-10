"use client";

import { useEffect, useState } from "react";
import { API_BASE, api } from "@/lib/api";
import type { AdminAudit, AdminNote, AdminSettings, AdminSummary } from "@/lib/types";
import type { User } from "../account/Login";

const PERIODS = [7, 30, 90];
const TARGETS: Record<string, string> = { ask: "질문 도우미 답변", evaluate: "면접 판정" };
const REASONS: Record<string, string> = { wrong: "내용이 틀림", vague: "뜻이 모호함", hard: "너무 어려움", slow: "너무 느림", other: "그 밖" };
const ASK: Record<string, string> = { answered: "근거로 답함", noEvidence: "근거 없음", guess: "추정으로 답함", matched: "준비된 답변", error: "오류" };
const TOPICS: Record<string, string> = { concept: "개념", location: "코드 위치", flow: "실행 흐름", interview: "면접 대비", other: "기타" };
const STEPS = ["파일 구조 읽기", "기능과 실행 순서 찾기", "코드 설명 만들기", "면접 질문 만들기", "마무리"];
const SETTINGS = [
  { name: "running_jobs", label: "동시에 돌리는 분석 수", hint: "기본 3. 0을 넣으면 기본값" },
  { name: "queued_jobs", label: "대기열 길이", hint: "기본 10" },
  { name: "analyses_per_client_hour", label: "한 사람이 한 시간에 할 수 있는 분석", hint: "기본 5" },
  { name: "analyses_total_hour", label: "전체가 한 시간에 할 수 있는 분석", hint: "기본 30" },
  { name: "daily_cost_limit", label: "하루 LLM 비용 상한 (달러)", hint: "0이면 상한 없음. 80%를 넘으면 경고, 넘으면 AI 호출을 멈춤" },
];

const num = (n: number | null | undefined) => (n === null || n === undefined ? "-" : n.toLocaleString("ko-KR"));
const pct = (n: number | null | undefined) => (n === null || n === undefined ? "-" : Math.round(n * 100) + "%");
const sec = (ms: number | null | undefined) => (ms === null || ms === undefined ? "-" : (ms / 1000).toFixed(1) + "초");
const secs = (s: number | null | undefined) => (s === null || s === undefined ? "-" : s + "초");
const usd = (n: number | null | undefined) => (n === null || n === undefined ? "-" : "$" + n.toFixed(n < 1 ? 3 : 2));

/** 직전 같은 기간의 값. 비교할 값이 없으면 비운다. */
function Tile({ label, value, before }: { label: string; value: string; before?: string }) {
  return (
    <div className="tile">
      <b>{value}</b>
      <span>{label}</span>
      {before !== undefined && before !== "-" && <small>직전 기간 {before}</small>}
    </div>
  );
}

function Rows({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  if (!rows.length) return <p className="empty">아직 보여 줄 만큼 기록이 없어요.</p>;
  return (
    <table>
      <thead>
        <tr>{head.map((h, i) => <th key={h} className={i ? "n" : undefined}>{h}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={String(row[0])}>
            {row.map((cell, i) => <td key={i} className={i ? "n" : undefined}>{cell}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** 화면마다 관리자가 남기는 기록: 제한값 조정 제안, 파서 추가 대상, 검토할 항목 등. */
function Notes({ area, title, notes, onChange }: { area: string; title: string; notes: AdminNote[]; onChange: (all: AdminNote[]) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const mine = notes.filter((n) => n.area === area);

  function send(request: Promise<AdminNote[]>) {
    request.then((all) => { onChange(all); setText(""); setError(""); }).catch((e) => setError(e instanceof Error ? e.message : "저장하지 못했어요."));
  }

  return (
    <div className="notes-box">
      <h3>{title}</h3>
      {mine.length > 0 && (
        <ul>
          {mine.map((n) => (
            <li key={n.id} data-done={n.done}>
              <label>
                <input
                  type="checkbox"
                  checked={n.done}
                  onChange={(e) => send(api<AdminNote[]>(`/api/admin/notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ done: e.target.checked }) }))}
                />
                <span>{n.text}</span>
              </label>
              <small>{new Date(n.at).toLocaleDateString("ko-KR")} {n.actor}</small>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) send(api<AdminNote[]>("/api/admin/notes", { method: "POST", body: JSON.stringify({ area, text }) }));
        }}
      >
        <input className="field" value={text} maxLength={300} onChange={(e) => setText(e.target.value)} aria-label={title} placeholder="기록할 내용 (사용자 정보는 적지 마세요)" />
        <button type="submit" className="ghost">기록</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}

function Settings({ settings, onChange }: { settings: AdminSettings; onChange: (next: AdminSettings) => void }) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [message, setMessage] = useState("");

  function save(name: string, value: string | number) {
    setMessage("");
    api<AdminSettings>("/api/admin/settings", { method: "PUT", body: JSON.stringify({ name, value }) })
      .then((next) => {
        onChange(next);
        setDraft((d) => ({ ...d, [name]: "" }));
        setMessage(next.needsApproval ? "변경을 올렸어요. 다른 관리자가 승인하면 반영됩니다." : "저장했어요. 관리자 기록에 남았습니다.");
      })
      .catch((e) => setMessage(e instanceof Error ? e.message : "저장하지 못했어요."));
  }

  function decide(name: string, approve: boolean) {
    setMessage("");
    api<AdminSettings>(`/api/admin/settings/${name}/${approve ? "approve" : "pending"}`, { method: approve ? "POST" : "DELETE" })
      .then((next) => { onChange(next); setMessage(approve ? "승인해서 반영했어요." : "변경을 버렸어요."); })
      .catch((e) => setMessage(e instanceof Error ? e.message : "처리하지 못했어요."));
  }
  const label = (name: string) => SETTINGS.find((s) => s.name === name)?.label ?? (name === "admins" ? "추가 관리자" : name);

  return (
    <section>
      <h2>설정</h2>
      {!settings.canEdit && <p className="empty">설정은 서버에 등록된 관리자(ADMIN_USERS)만 바꿀 수 있어요.</p>}
      <table>
        <thead>
          <tr><th>항목</th><th className="n">지금 값</th><th className="n">바꿀 값</th></tr>
        </thead>
        <tbody>
          {SETTINGS.map((s) => (
            <tr key={s.name}>
              <td>{s.label}<br /><small>{s.hint}</small></td>
              <td className="n">{settings.values[s.name] && settings.values[s.name] !== "0" ? settings.values[s.name] : "기본값"}</td>
              <td className="n">
                <form onSubmit={(e) => { e.preventDefault(); if (draft[s.name]) save(s.name, Number(draft[s.name])); }}>
                  <input className="field" type="number" min="0" step="any" disabled={!settings.canEdit} aria-label={s.label} value={draft[s.name] ?? ""} onChange={(e) => setDraft({ ...draft, [s.name]: e.target.value })} />
                  <button type="submit" className="ghost" disabled={!settings.canEdit}>저장</button>
                </form>
              </td>
            </tr>
          ))}
          <tr>
            <td>추가 관리자<br /><small>사용자 id를 쉼표로 구분 (예: github:12345). 볼 수만 있고 설정은 못 바꿉니다</small></td>
            <td className="n">{settings.values.admins || "없음"}</td>
            <td className="n">
              <form onSubmit={(e) => { e.preventDefault(); save("admins", draft.admins ?? ""); }}>
                <input className="field" disabled={!settings.canEdit} aria-label="추가 관리자" value={draft.admins ?? ""} onChange={(e) => setDraft({ ...draft, admins: e.target.value })} />
                <button type="submit" className="ghost" disabled={!settings.canEdit}>저장</button>
              </form>
            </td>
          </tr>
        </tbody>
      </table>
      {settings.needsApproval && <p>등록된 관리자가 둘 이상이라, 한 사람이 올린 변경은 다른 관리자가 승인해야 반영됩니다.</p>}
      {settings.pending.length > 0 && (
        <>
          <h3>승인을 기다리는 변경</h3>
          <table>
            <thead>
              <tr><th>항목</th><th className="n">바꿀 값</th><th className="n">올린 사람</th><th className="n">처리</th></tr>
            </thead>
            <tbody>
              {settings.pending.map((p) => (
                <tr key={p.name}>
                  <td>{label(p.name)}</td>
                  <td className="n">{p.value || "없음"}</td>
                  <td className="n">{p.actor}</td>
                  <td className="n">
                    <form onSubmit={(e) => e.preventDefault()}>
                      <button type="button" className="ghost" disabled={!settings.canEdit} onClick={() => decide(p.name, true)}>승인</button>
                      <button type="button" className="ghost" disabled={!settings.canEdit} onClick={() => decide(p.name, false)}>버리기</button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}

/** 사용 지표를 보는 화면. 질문, 답변, 코드는 어디에도 나오지 않는다. */
export function Admin({ user }: { user: User | null }) {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<AdminSummary | null>(null);
  const [audits, setAudits] = useState<AdminAudit[]>([]);
  const [notes, setNotes] = useState<AdminNote[]>([]);
  const [settings, setSettings] = useState<AdminSettings | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user?.admin) return;
    setError("");
    Promise.all([
      api<AdminSummary>(`/api/admin/summary?days=${days}`).then(setData),
      api<AdminNote[]>("/api/admin/notes").then(setNotes),
      api<AdminSettings>("/api/admin/settings").then(setSettings),
    ])
      .then(() => api<AdminAudit[]>("/api/admin/audits"))
      .then(setAudits)
      .catch((e) => setError(e instanceof Error ? e.message : "불러오지 못했어요."));
  }, [days, user]);

  async function download() {
    try {
      const response = await fetch(`${API_BASE}/api/admin/export.csv?days=${days}`, { credentials: "include" });
      if (!response.ok) throw new Error();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = `vibeon-metrics-${days}d.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
      setAudits(await api<AdminAudit[]>("/api/admin/audits"));
    } catch {
      setError("내보내지 못했어요.");
    }
  }

  if (!user?.admin)
    return (
      <main className="admin">
        <div className="admin-head"><h1>관리자 페이지</h1></div>
        <p>{user ? "관리자 계정만 볼 수 있어요." : "관리자 계정으로 로그인해야 볼 수 있어요."}</p>
        <p><a className="link" href={user ? "#" : "#/login"}>{user ? "처음으로" : "로그인"}</a></p>
      </main>
    );

  const a = data?.analysis;
  const o = data?.overview;
  const b = data?.previous;
  const llmRow = (r: AdminSummary["llm"]["byLabel"][number] | AdminSummary["llm"]["byEffort"][number], name: string) =>
    [name, num(r.calls), num(r.failed), num(r.retries), num(r.inputTokens), num(r.outputTokens), usd(r.cost), sec(r.avgMs)];
  return (
    <main className="admin">
      <div className="admin-head">
        <h1>관리자 페이지</h1>
        <div className="modes" role="group" aria-label="기간">
          {PERIODS.map((p) => (
            <button key={p} type="button" aria-pressed={days === p} onClick={() => setDays(p)}>최근 {p}일</button>
          ))}
        </div>
        <a className="link" href="#">서비스로 돌아가기</a>
      </div>
      <p>
        숫자만 모읍니다. 계정, 저장소 이름, 코드, 질문과 답변 내용은 이 화면 어디에도 나오지 않습니다. 표본이
        {" "}{data?.minSamples ?? 5}건보다 적은 세부 항목은 합쳐서만 보여 줍니다. 날짜는 UTC 기준입니다.
      </p>
      {error && <p className="error" role="alert">{error}</p>}

      {data && a && o && b && (
        <>
          {data.warnings.length > 0 && (
            <section className="warnings" role="alert">
              <h2>확인이 필요한 것</h2>
              <ul>{data.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </section>
          )}

          <section>
            <h2>개요</h2>
            <div className="tiles">
              <Tile label="분석 요청" value={num(o.analyses)} before={num(b.analyses)} />
              <Tile label="분석 성공률" value={pct(o.successRate)} before={pct(b.successRate)} />
              <Tile label="평균 분석 시간" value={secs(o.avgSeconds)} before={secs(b.avgSeconds)} />
              <Tile label="LLM 비용 (추정)" value={usd(o.cost)} before={usd(b.cost)} />
              <Tile label="한도 초과" value={num(o.limits)} before={num(b.limits)} />
              <Tile label="대기열 최댓값" value={num(o.queueMax)} before={num(b.queueMax)} />
            </div>
            <h3>날짜별</h3>
            <Rows
              head={["날짜", "분석", "로그인", "질문", "판정", "튜토리얼", "비용"]}
              rows={data.daily.map((d) => [d.day, d.analyses, d.logins, d.asks, d.evaluations, d.tours, usd(d.cost)])}
            />
          </section>

          <section>
            <h2>분석</h2>
            <div className="tiles">
              <Tile label="성공" value={num(a.done)} />
              <Tile label="실패" value={num(a.failed)} />
              <Tile label="취소" value={num(a.canceled)} />
              <Tile label="걸린 시간 중앙값" value={secs(a.p50Seconds)} />
              <Tile label="걸린 시간 95번째 값" value={secs(a.p95Seconds)} />
              <Tile label="평균 대기 시간" value={secs(a.avgWaitSeconds)} />
              <Tile label="GitHub 주소" value={num(a.github)} />
              <Tile label="zip·폴더" value={num(a.zip)} />
              <Tile label="비공개 저장소" value={num(a.private)} />
              <Tile label="평균 기능 수" value={num(a.avgFeatures)} />
              <Tile label="평균 질문 수" value={num(a.avgQuestions)} />
            </div>
            <h3>실패한 단계</h3>
            <Rows head={["단계", "횟수"]} rows={a.failedSteps.map((f) => [STEPS[Number(f.step)] ?? f.step, f.count])} />
            <h3>실패 이유</h3>
            <Rows head={["이유 코드", "횟수"]} rows={a.failures.map((f) => [f.reason, f.count])} />
            <h3>저장소 규모</h3>
            <Rows head={["파일 수 구간", "분석 수"]} rows={a.files.map((f) => [f.bucket, f.count])} />
            <Rows head={["크기 구간", "분석 수"]} rows={a.sizes.map((f) => [f.bucket, f.count])} />
            <Notes area="limits" title="제한값 조정 제안" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>저장소 프로필</h2>
            <h3>언어 (저장소 수와 평균 파일 비율)</h3>
            <Rows head={["언어", "저장소 수", "평균 비율"]} rows={data.repos.languages.map((l) => [l.lang, l.repos, pct(l.share)])} />
            <h3>기술 이름</h3>
            <Rows head={["기술", "저장소 수"]} rows={data.repos.tags.map((t) => [t.tag, t.count])} />
            <h3>전용 파서가 없는 확장자</h3>
            <Rows head={["확장자", "저장소 수", "파일 수"]} rows={data.repos.unsupported.map((e) => [e.ext, e.repos, e.files])} />
            <Notes area="parser" title="파서 추가 대상" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>LLM</h2>
            <div className="tiles">
              <Tile label="호출" value={num(data.llm.calls)} />
              <Tile label="실패" value={num(data.llm.failed)} />
              <Tile label="다시 부른 호출" value={num(data.llm.retries)} />
              <Tile label="입력 토큰" value={num(data.llm.inputTokens)} />
              <Tile label="출력 토큰" value={num(data.llm.outputTokens)} />
              <Tile label="비용 (추정)" value={usd(data.llm.cost)} />
              <Tile label="평균 응답 시간" value={sec(data.llm.avgMs)} />
            </div>
            <h3>기능별</h3>
            <Rows head={["기능", "호출", "실패", "재시도", "입력 토큰", "출력 토큰", "비용", "평균 시간"]} rows={data.llm.byLabel.map((r) => llmRow(r, r.label))} />
            <h3>effort별</h3>
            <Rows head={["effort", "호출", "실패", "재시도", "입력 토큰", "출력 토큰", "비용", "평균 시간"]} rows={data.llm.byEffort.map((r) => llmRow(r, r.effort))} />
            <h3>응답 상태</h3>
            <Rows head={["상태", "횟수"]} rows={data.llm.statuses.map((s) => [s.status, s.count])} />
            <Notes area="effort" title="effort 기본값 변경 기록" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>품질</h2>
            <div className="tiles">
              <Tile label="근거가 확인된 단계" value={pct(data.quality.provenShare)} />
              <Tile label="추정으로 표시된 단계" value={data.quality.provenShare === null ? "-" : pct(1 - data.quality.provenShare)} />
              <Tile label="면접 판정 인용 일치율" value={pct(data.quality.quoteMatch)} />
              <Tile label="도우미 답변 중 추정" value={pct(data.quality.guessShare)} />
            </div>
            <h3>AI가 결과를 못 낸 이유</h3>
            <Rows head={["이유 코드", "횟수"]} rows={data.quality.refusals.map((s) => [s.status, s.count])} />
            <Notes area="quality" title="품질 확인 기록" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>면접</h2>
            <div className="tiles">
              <Tile label="답변 판정" value={num(data.interview.evaluations)} />
              <Tile label="판정 실패" value={num(data.interview.failed)} />
              <Tile label="판정 평균 시간" value={sec(data.interview.avgMs)} />
              <Tile label="핵심을 짚은 비율" value={pct(data.interview.hitRate)} />
              <Tile label="끝까지 본 면접" value={num(data.interview.sessions)} />
              <Tile label="낱말 판정으로 바뀐 비율" value={pct(data.interview.fallbackRate)} />
              <Tile label="모르겠어요 비율" value={pct(data.interview.dontKnowRate)} />
              <Tile label="꼬리 질문에 답한 수" value={num(data.interview.followUps)} />
              <Tile label="꼬리 질문으로 더 짚은 비율" value={pct(data.interview.followUpGain)} />
            </div>
            <h3>질문 순서별 짚음률</h3>
            <Rows
              head={["질문", "답변 수", "짚음률", "표시"]}
              rows={data.interview.items.map((i) => [i.slot + "번째", i.answers, pct(i.hitRate), i.level === "easy" ? "쉬움" : i.level === "hard" ? "어려움" : "-"])}
            />
            <Notes area="interview" title="검토할 면접 항목" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>질문 도우미</h2>
            <div className="tiles">
              <Tile label="질문" value={num(data.ask.total)} />
              <Tile label="평균 응답 시간" value={sec(data.ask.avgMs)} />
            </div>
            <h3>주제별</h3>
            <Rows head={["주제", "질문 수", "근거 없음"]} rows={data.ask.topics.map((t) => [TOPICS[t.topic] ?? t.topic, t.count, t.noEvidence])} />
            <h3>답변 출처</h3>
            <Rows head={["결과", "횟수"]} rows={data.ask.byStatus.map((s) => [ASK[s.status] ?? s.status, s.count])} />
            <h3>사용자 평가</h3>
            <Rows
              head={["대상", "도움 됨", "아쉬움", "아쉬운 이유"]}
              rows={data.feedback.map((f) => [
                TARGETS[f.target] ?? f.target, f.up, f.down,
                f.reasons.map((r) => `${REASONS[r.reason] ?? r.reason} ${r.count}`).join(", ") || "-",
              ])}
            />
            <Notes area="ask" title="준비된 답변으로 추가할 것" notes={notes} onChange={setNotes} />
          </section>

          <section>
            <h2>여정</h2>
            <div className="tiles">
              <Tile label="방문" value={num(data.journey.visits)} />
              <Tile label="재방문 비율" value={pct(data.journey.returnRate)} />
              <Tile label="튜토리얼 시작" value={num(data.journey.tourStarts)} />
              <Tile label="튜토리얼 완료" value={num(data.journey.tourFinished)} />
              <Tile label="예시 프로젝트 열기" value={num(data.journey.exampleOpens)} />
              <Tile label="로그인 성공" value={num(data.journey.logins)} />
              <Tile label="로그인 실패" value={num(data.journey.loginFailures)} />
              <Tile label="PDF로 저장" value={num(data.journey.pdfExports)} />
              <Tile label="결과 불러오기" value={num(data.journey.resultLoads)} />
            </div>
            <h3>튜토리얼을 그만둔 단계</h3>
            <Rows head={["단계", "횟수"]} rows={data.journey.tourExits.map((t) => [t.step, t.count])} />
          </section>

          <section>
            <h2>운영</h2>
            <div className="tiles">
              <Tile label="오늘 LLM 비용 (추정)" value={usd(data.costToday)} />
              <Tile label="하루 비용 상한" value={data.costLimit > 0 ? usd(data.costLimit) : "없음"} />
              <Tile label="대기열 최댓값" value={num(data.operations.queueMax)} />
              <Tile label="질문·답변 보관에 동의한 사람" value={num(data.consents.keepText)} />
              <Tile label="학습 사용에 동의한 사람" value={num(data.consents.training)} />
              <Tile label="보관 중인 질문·답변" value={num(data.consents.texts)} />
            </div>
            <h3>한도 초과</h3>
            <Rows head={["종류", "횟수"]} rows={data.operations.limits.map((l) => [l.reason, l.count])} />
            <h3>오류 코드</h3>
            <Rows head={["코드", "횟수"]} rows={data.operations.errors.map((l) => [l.reason, l.count])} />
          </section>

          {settings && <Settings settings={settings} onChange={setSettings} />}

          <section>
            <h2>감사 로그</h2>
            <p><button type="button" className="ghost" onClick={() => void download()}>집계를 CSV로 내보내기 (최근 {days}일)</button></p>
            <Rows
              head={["시각", "관리자", "한 일"]}
              rows={audits.map((x, i) => [new Date(x.at).toLocaleString("ko-KR") + (i ? "" : " (최근)"), x.actor, x.action])}
            />
          </section>
        </>
      )}
    </main>
  );
}
