"use client";

import { useCallback, useEffect, useState } from "react";
import { allNodes, isExample, openProject, trail } from "@/lib/mock/data";
import { Start } from "./start/Start";
import { Diagram } from "./map/Diagram";
import { CodeView } from "./map/CodeView";
import { Overview } from "./map/Overview";
import { Trace } from "./map/Trace";
import { Questions } from "./map/Questions";
import { Summary } from "./summary/Summary";
import { Assistant } from "./assistant/Assistant";
import { Interview } from "./interview/Interview";
import { replayTour } from "./tour/Tour";
import { Login, type User } from "./account/Login";
import { UserMenu } from "./account/UserMenu";
import { Erd } from "./map/Erd";
import { Flow } from "./map/Flow";
import { erd, flows } from "@/lib/mock/diagrams";
import type { Step } from "@/lib/mock/answers";
import type { CodeNote, Consent, InterviewItem, MapNode, Me, Source } from "@/lib/types";
import type { Result } from "@/lib/loadResult";
import { api } from "@/lib/api";
import { track } from "@/lib/track";
import { Admin } from "./admin/Admin";
import { Privacy } from "./account/Privacy";
import { PENDING_CONSENT } from "./account/Login";

const KEY = "vibe-known";
const LEVELS = ["전체 구조", "영역", "기능과 코드"];
// 기능 흐름 지도는 두 단계다. 코드 단계는 기능 화면 안에서 넘긴다
const FLOW_LEVELS = ["전체 구조", "기능 흐름"];

// 서버의 한도: 코드 20개, 합쳐서 4만 자
const MAX_SOURCES = 20;
const MAX_SOURCE_CHARS = 40000;

/** 서버에 함께 보낼 코드. 한도 안에서 앞에서부터 담는다. */
function sourcesOf(nodes: MapNode[]): Source[] {
  const out: Source[] = [];
  let size = 0;
  for (const { code } of nodes) {
    if (!code || out.length === MAX_SOURCES || size + code.source.length > MAX_SOURCE_CHARS) continue;
    size += code.source.length;
    out.push({ path: code.path, startLine: code.startLine, source: code.source });
  }
  return out;
}

const mapHash = (path: string[]) => "#/map" + (path.length ? "/" + path.join("/") : "");

export function App() {
  // 주소를 읽기 전에 시작 화면을 그리면 저장해 둔 입력값을 지우므로 null로 기다린다
  const [hash, setHash] = useState<string | null>(null);
  const [known, setKnown] = useState<Set<string>>(new Set());
  const [asking, setAsking] = useState(false);
  const [step, setStep] = useState<Step | null>(null);
  const [picked, setPicked] = useState<CodeNote | null>(null);
  // 로그인 상태도 결과처럼 메모리에만 둔다
  const [user, setUser] = useState<User | null>(null);
  // 한 번 연 면접은 코드를 보고 돌아와도 이어지도록 계속 둔다.
  const [interviewed, setInterviewed] = useState(false);
  // 실제 분석 결과의 면접 항목. 예시 프로젝트를 볼 때는 쓰지 않는다
  const [interview, setInterview] = useState<InterviewItem[]>([]);
  const [loginFailed, setLoginFailed] = useState(false);
  // 선택 동의와, 지금 연 프로젝트의 질문·답변을 보관해도 되는지
  const [consent, setConsent] = useState<Consent>({ keepText: false, training: false });
  const [store, setStore] = useState(false);
  useEffect(() => {
    if (hash === "#/interview") setInterviewed(true);
  }, [hash]);

  useEffect(() => {
    const sync = () => {
      setHash(window.location.hash);
      window.scrollTo(0, 0);
    };
    sync();
    window.addEventListener("hashchange", sync);
    try {
      setKnown(new Set(JSON.parse(localStorage.getItem(KEY) ?? "[]")));
    } catch {
      /* 저장된 값이 깨졌으면 빈 상태로 시작 */
    }
    // 사용 지표: 다시 온 브라우저인지만 센다
    track("visit", { returning: localStorage.getItem("vibeon-visited") === "1" });
    localStorage.setItem("vibeon-visited", "1");
    // 로그인에 실패하면 서버가 ?loginError=1을 붙여 돌려보낸다
    if (new URLSearchParams(window.location.search).has("loginError")) {
      setLoginFailed(true);
      window.history.replaceState(null, "", window.location.pathname + "#/login");
      setHash("#/login");
    }
    // 세션 쿠키가 있으면 로그인된 상태다. 401이면 손님으로 둔다
    api<Me>("/api/me")
      .then((me) => {
        setUser({ nickname: me.name, provider: me.provider, admin: me.admin });
        // 가입할 때 고른 선택 동의를 로그인이 끝난 뒤에 저장한다
        const pending = sessionStorage.getItem(PENDING_CONSENT);
        sessionStorage.removeItem(PENDING_CONSENT);
        return pending
          ? api<Consent>("/api/me/consent", { method: "PUT", body: pending })
          : api<Consent>("/api/me/consent");
      })
      .then(setConsent)
      .catch(() => {});
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  // 튜토리얼이 마지막에 로그인으로 안내할지 정할 수 있게 적어 둔다
  useEffect(() => void document.body.toggleAttribute("data-signed-in", !!user), [user]);

  const logout = useCallback(() => {
    api<void>("/api/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
  }, []);

  // 탈퇴: 서버가 계정의 세션과 토큰을 모두 지운다
  const leave = useCallback(() => {
    api<void>("/api/me", { method: "DELETE" }).catch(() => {});
    setUser(null);
  }, []);

  const toggle = useCallback((id: string) => {
    setKnown((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      localStorage.setItem(KEY, JSON.stringify([...next]));
      return next;
    });
  }, []);

  const go = useCallback((path: string[]) => {
    window.location.hash = mapHash(path);
  }, []);
  const start = useCallback(() => {
    openProject(null);
    track("example_open", {});
    go([]);
  }, [go]);
  const load = useCallback(({ map, interview, shareable }: Result, keep = false) => {
    setStore(keep && shareable);
    openProject(map);
    setInterview(interview);
    setInterviewed(false);
    go([]);
  }, [go]);

  if (hash === null) return null;
  const account = user ? <UserMenu user={user} onLogout={logout} onLeave={leave} consent={consent} onConsent={setConsent} /> : <a className="head-login" href="#/login">로그인</a>;
  const [, route, ...ids] = hash.split("/");
  if (route === "login") return <Login failed={loginFailed} />;
  if (route === "admin") return <Admin user={user} />;
  if (route === "privacy") return <Privacy />;
  if (!["map", "summary", "interview", "erd", "flow"].includes(route)) return <Start onDone={start} onLoad={load} user={user} canKeep={consent.keepText} account={account} />;
  // ERD, 흐름, 튜토리얼은 예시 데이터만 있으므로 불러온 결과에서는 숨긴다
  const example = isExample();
  // 면접관 모드는 예시이거나, 분석 결과에 면접 항목이 있을 때 연다
  const canInterview = example || interview.length > 0;
  const view = example || route === "summary" || (route === "interview" && canInterview) ? route : "map";
  const interviewing = view === "interview";

  const found = trail(view === "map" ? ids : []);
  const flowMap = !!found[0].children?.some((c) => c.flow);
  const nodes = flowMap ? found.slice(0, 2) : found;
  const node = nodes[nodes.length - 1];
  const path = nodes.slice(1).map((n) => n.id);
  const depth = path.length;
  const ids15 = allNodes().flatMap((n) => n.node.questions.map((q) => q.id));
  const total = ids15.length;
  const ready = ids15.filter((id) => known.has(id)).length;
  const showTabs = example && ((view === "map" && depth === 0) || view === "erd" || view === "flow");
  const tabs = showTabs && (
    <nav className="view-tabs" aria-label="그림 바꾸기">
      <a href={mapHash([])} aria-current={view === "map" ? "page" : undefined}>구조</a>
      <a href="#/erd" aria-current={view === "erd" ? "page" : undefined}>ERD</a>
      <a href="#/flow" aria-current={view === "flow" ? "page" : undefined}>흐름</a>
    </nav>
  );
  // 음성 설명의 강조는 해당 화면에 있을 때만 적용한다.
  const focus = view === "map" && step?.path.join("/") === path.join("/") ? step : null;
  // 기능 화면은 코드가 단계에 있어, 고른 줄 해설이 어느 단계의 것인지로 지금 보는 코드를 안다
  const steps = node.children?.filter((c) => c.code) ?? [];
  const current = steps.find((c) => picked && c.code?.notes.includes(picked));
  const context = { path, note: view === "map" && (node.code || current) ? picked : null };
  const asked = example
    ? null
    : {
        // 지금 보는 코드를 맨 앞에 둔다. 전체 구조에서는 기능마다 앞의 세 단계
        sources: sourcesOf(
          node.code ? [node] : depth === 0 ? (node.children ?? []).flatMap((f) => (f.children ?? []).slice(0, 3))
            : [...(current ? [current] : []), ...steps.filter((c) => c !== current)]
        ),
        hints: [...node.questions.slice(0, 2).map((q) => q.q), "실패하면 사용자에게 무엇이 보여?"],
        store: store && consent.keepText,
      };
  const sourcesFor = (where: string[]) => sourcesOf(where.length ? trail(where).at(-1)?.children ?? [] : []);

  return (
    <div className="shell" data-depth={view === "map" ? depth : 0} data-asking={asking && !interviewing}>
      <header>
        <a className="brand" href="#">바이브온</a>
        <nav>
          <a href={mapHash([])} aria-current={view === "map" || view === "erd" || view === "flow" ? "page" : undefined}>지도</a>
          {canInterview && <a href="#/interview" aria-current={interviewing ? "page" : undefined}>면접관 모드</a>}
          <a href="#/summary" aria-current={view === "summary" ? "page" : undefined}>면접 전 요약</a>
        </nav>
        {example && <button className="replay-tour" onClick={replayTour}>튜토리얼</button>}
        <span className="score">
          {total}개 중 <b>{ready}</b>개 준비됨
        </span>
        {/* 결과는 탭을 닫으면 사라지므로 PDF 저장을 늘 보이게 둔다 */}
        <button type="button" className="head-pdf" onClick={() => { track("pdf_export", {}); window.print(); }}>PDF로 저장</button>
        {account}
      </header>

      {canInterview && (interviewed || interviewing) && (
        <div hidden={!interviewing}>
          <Interview active={interviewing} go={go} real={example ? null : interview} sourcesFor={sourcesFor} store={store && consent.keepText} />
        </div>
      )}

      {interviewing ? null : view === "summary" ? (
        <Summary known={known} go={go} />
      ) : view === "erd" || view === "flow" ? (
        <div className="layout single">
          <main>
            {tabs}
            <div className="title">
              <h1>{view === "erd" ? "ERD" : "핵심 실행 흐름"}</h1>
              <p>{view === "erd" ? "DB 정의 파일에서 읽은 테이블과 관계입니다. 표의 이름을 누르면 정의한 코드로 갑니다." : "사용자 동작이 함수, 데이터를 거쳐 화면에 보이기까지의 순서입니다."}</p>
            </div>
            {view === "erd" ? <Erd data={erd} go={go} /> : <Flow flows={flows} go={go} />}
          </main>
        </div>
      ) : (
        <div className="layout">
          <aside className="gauge" aria-label="현재 깊이">
            <ol>
              {(flowMap ? FLOW_LEVELS : LEVELS).map((label, i) => (
                <li key={label} data-state={i === depth ? "now" : i < depth ? "past" : "below"}>
                  {i < depth ? (
                    <a href={mapHash(path.slice(0, i))}>
                      <small>{label}</small>
                      {nodes[i].name}
                    </a>
                  ) : (
                    <span>
                      <small>{label}</small>
                      {i === depth ? node.name : "아직 안 내려감"}
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </aside>

          <main key={node.id}>
            {tabs}
            <div className="title">
              {depth > 0 && (
                <a className="up" href={mapHash(path.slice(0, -1))}>
                  한 단계 위로: {nodes[depth - 1].name}
                </a>
              )}
              <h1>{node.name}</h1>
              <p className="tech">{node.tech}</p>
              <p>{node.summary}</p>
            </div>

            {flowMap && depth === 0 && <Overview node={node} onOpen={(id) => go([id])} />}
            {node.flow && <Trace feature={node} onSelect={setPicked} />}
            {!flowMap && node.children && (
              <>
                <p className="hint">블록을 누르면 한 단계 더 들어갑니다.</p>
                <Diagram node={node} known={known} focus={focus?.block} onOpen={(id) => go([...path, id])} />
              </>
            )}
            {node.code && <CodeView code={node.code} focus={focus?.lines} onSelect={setPicked} />}

            <section className="explain" data-spot={focus?.spot === "explain"}>
              <h2>{node.flow ? "이 기능을 이렇게 설명하세요" : "이렇게 설명하세요"}</h2>
              <p className="pitch">{node.pitch}</p>
              {node.why && (
                <dl>
                  <dt>{flowMap ? "이유" : "선택"}</dt>
                  <dd>{node.why.choice}</dd>
                  <dt>대안</dt>
                  <dd>{node.why.alternative}</dd>
                  <dt>{flowMap ? "약점" : "한계"}</dt>
                  <dd>{node.why.limit}</dd>
                </dl>
              )}
            </section>

            {node.questions.length > 0 && <Questions items={node.questions} known={known} toggle={toggle} />}
          </main>
        </div>
      )}

      {/* 면접 중에는 답이 보이지 않도록 질문 도우미를 숨긴다. */}
      {!interviewing && <Assistant open={asking} setOpen={setAsking} context={context} onStep={setStep} real={asked} />}
    </div>
  );
}
