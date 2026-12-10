"use client";

import { useEffect, useRef, useState } from "react";
import { replayTour } from "../tour/Tour";
import type { User } from "../account/Login";
import { parseResult, type Result } from "@/lib/loadResult";
import { track } from "@/lib/track";
import { cancelAnalysis, submitProject, waitForMap, type Project } from "@/lib/analysis";
import { keep, zipFolder } from "@/lib/zipFolder";
import type { MapNode } from "@/lib/types";

const DEV = process.env.NODE_ENV !== "production";
const RESULT_LIMIT = 20 * 1024 * 1024;

const STEPS = [
  "파일 구조 읽는 중",
  "기능과 실행 순서 찾는 중",
  "코드 설명 만드는 중",
  "면접 질문 만드는 중",
];

const MB = 1024 * 1024;
const ZIP_LIMIT = 30 * MB;
const FOLDER_LIMIT = 100 * MB;

type Mode = "github" | "file";
type Picked = { name: string; size: number; count?: number; zip?: File; files?: File[] };

const mb = (n: number) => (n / MB).toFixed(1) + "MB";
const AGREED_KEY = "vibeon-llm-agreed";
export const DRAFT_KEY = "vibeon-draft";
const LAYERS = ["전체 구조", "영역", "기능과 코드"];

export function Start({
  onDone, onLoad, user, canKeep, account,
}: {
  onDone: () => void;
  /** keep: 이 프로젝트의 질문과 답변을 보관해도 된다고 골랐는지 */
  onLoad: (result: Result, keep?: boolean) => void;
  user: User | null;
  /** 질문과 답변 보관에 동의한 사용자인지 (선택 동의) */
  canKeep: boolean;
  /** 헤더와 같은 계정 메뉴. 로그인 직후 시작 화면으로 튕긴 것처럼 보이지 않게 보여 준다 */
  account: React.ReactNode;
}) {
  const [keepTexts, setKeepTexts] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [mode, setMode] = useState<Mode>("github");
  const [url, setUrl] = useState("");
  const [picked, setPicked] = useState<Picked | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const [step, setStep] = useState(-1);
  const [queue, setQueue] = useState(0);
  const [failed, setFailed] = useState("");
  const [confirming, setConfirming] = useState(false);
  const ask = useRef<HTMLDialogElement>(null);
  // 예시 둘러보기는 서버 없이 진행 화면만 보여 준다
  const [demo, setDemo] = useState(false);
  const [busy, setBusy] = useState(false);
  // 지금 진행 중인 분석. 취소하거나 화면을 벗어나면 stopped가 켜진다
  const run = useRef<{ stopped: boolean; id?: string }>({ stopped: true });
  const running = busy || step >= 0 || queue > 0;

  useEffect(() => () => void (run.current.stopped = true), []);

  useEffect(() => {
    if (!demo || step < 0) return;
    const t = setTimeout(() => (step < STEPS.length - 1 ? setStep(step + 1) : onDone()), 650);
    return () => clearTimeout(t);
  }, [demo, step, onDone]);

  function showExample() {
    setDemo(true);
    setStep(0);
  }

  function stop() {
    setBusy(false);
    setDemo(false);
    setQueue(0);
    setStep(-1);
  }

  async function project(): Promise<Project> {
    if (mode === "github") {
      const address = url.trim().replace(/^http:\/\//, "https://");
      return { kind: "github", url: address.startsWith("https://") ? address : "https://" + address };
    }
    if (picked!.zip) return { kind: "zip", name: picked!.name, data: picked!.zip };
    const data = await zipFolder(picked!.files!);
    if (data.size > ZIP_LIMIT) throw new Error(`폴더를 압축해도 ${mb(data.size)}예요. 30MB 이하가 되도록 필요 없는 파일을 빼 주세요.`);
    return { kind: "zip", name: picked!.name + ".zip", data };
  }

  async function analyze() {
    const current: { stopped: boolean; id?: string } = { stopped: false };
    run.current = current;
    setFailed("");
    setBusy(true);
    setStep(0);
    try {
      const job = await submitProject(await project());
      current.id = job.id;
      // 접수되는 사이에 취소했으면 서버의 작업도 지운다
      if (current.stopped) return void cancelAnalysis(job.id).catch(() => {});
      const result = await waitForMap(
        job,
        (state) => {
          setQueue(state.queuePosition ?? 0);
          setStep(state.step);
        },
        () => current.stopped
      );
      if (result) onLoad(result, keepTexts && mode === "github");
    } catch (e) {
      if (current.stopped) return;
      stop();
      setFailed(e instanceof Error ? e.message : "분석하지 못했어요.");
    }
  }

  // shortcut: 동의는 탭을 닫기 전까지만 기억한다, 브라우저 저장 허용(FR-12)이 정해지면 바꾼다
  useEffect(() => {
    setAgreed(sessionStorage.getItem(AGREED_KEY) === "1");
    // 로그인하러 가기 전에 넣은 주소를 되살린다
    const draft = sessionStorage.getItem(DRAFT_KEY);
    if (draft) setUrl(draft);
    sessionStorage.removeItem(DRAFT_KEY);
  }, []);

  function agree(value: boolean) {
    setAgreed(value);
    sessionStorage.setItem(AGREED_KEY, value ? "1" : "0");
  }

  // 분석 중에 탭을 닫으면 처음부터 다시 해야 하므로 브라우저 경고를 띄운다
  useEffect(() => {
    if (!running) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [running]);

  function cancel() {
    const { id } = run.current;
    run.current.stopped = true;
    if (!demo && id) cancelAnalysis(id).catch(() => {}); // 이미 끝난 작업이면 지울 것이 없다
    setConfirming(false);
    stop();
  }

  function switchMode(next: Mode) {
    setMode(next);
    setError("");
  }

  function takeZip(file: File | undefined) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setPicked(null);
      setError("zip 파일만 올릴 수 있어요. 폴더라면 '폴더 고르기'를 쓰세요.");
      return;
    }
    if (file.size > ZIP_LIMIT) {
      setPicked(null);
      setError(`zip이 ${mb(file.size)}예요. node_modules를 빼고 다시 압축해 30MB 이하로 올려 주세요.`);
      return;
    }
    setError("");
    setPicked({ name: file.name, size: file.size, zip: file });
  }

  function takeFolder(list: FileList | null) {
    if (!list?.length) return;
    const files = [...list].filter((f) => keep(f.webkitRelativePath));
    const size = files.reduce((n, f) => n + f.size, 0);
    const name = list[0].webkitRelativePath.split("/")[0];
    if (!files.length) {
      setPicked(null);
      setError("빼는 폴더(node_modules 등)를 제외하니 남은 파일이 없어요.");
      return;
    }
    if (size > FOLDER_LIMIT) {
      setPicked(null);
      setError(`빼는 폴더를 제외해도 ${mb(size)}예요. 100MB 이하인 프로젝트만 분석할 수 있어요.`);
      return;
    }
    setError("");
    setPicked({ name, size, count: files.length, files });
  }

  async function loadFile(file: File | undefined) {
    if (!file) return;
    if (file.size > RESULT_LIMIT) {
      setLoadError("결과 파일은 20MB까지 열 수 있어요.");
      return;
    }
    try {
      onLoad(parseResult(await file.text()));
      track("result_load", {});
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "파일을 읽지 못했어요.");
    }
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (mode === "github" && !/^(https?:\/\/)?github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(url.trim())) {
      setError("github.com/아이디/저장소 형식으로 입력하세요.");
      return;
    }
    if (mode === "file" && !picked) {
      setError("zip 파일이나 폴더를 먼저 골라 주세요.");
      return;
    }
    setError("");
    // 분석은 LLM 비용이 들어 로그인한 사람만 한다, 손님에게는 로그인할지 묻는다
    if (!user) {
      if (mode === "github") sessionStorage.setItem(DRAFT_KEY, url.trim());
      ask.current?.showModal();
      return;
    }
    void analyze();
  }

  return (
    <main className="start">
      <div className="start-account">{account}</div>
      <div className="start-copy">
        <p className="start-brand">바이브온</p>
        <h1>
          내가 만든 프로젝트,
          <br />
          코드 한 줄까지 설명하기
        </h1>
        <p>
          저장소를 넣으면 전체 구조를 지도로 보여줍니다. 큰 덩어리부터 눌러 내려가며, 단계마다 면접관이 물을 질문에
          답해 보세요.
        </p>

        {failed ? (
          <div className="run" role="alert">
            <h2>분석하지 못했어요</h2>
            <p>{failed}</p>
            <div className="row">
              <button type="button" className="primary" onClick={() => void analyze()}>다시 시도</button>
              <button type="button" className="link" onClick={() => setFailed("")}>다른 프로젝트 넣기</button>
            </div>
          </div>
        ) : !running && !user ? (
          <>
            {/* 손님은 예시로 한 바퀴 둘러본 뒤 로그인해서 자기 프로젝트를 넣는다 */}
            <div className="guest">
              <button type="button" className="primary example-link" onClick={showExample}>
                예시 프로젝트로 둘러보기
              </button>
              <button type="button" className="link tour-link" onClick={replayTour}>튜토리얼 보기</button>
            </div>
            <p className="hint">
              내 프로젝트 분석은 로그인한 뒤에 할 수 있어요. 이미 둘러봤다면 <a href="#/login">로그인</a>하세요.
            </p>
            <p className="notice">
              예시는 준비된 데이터로 보여 줍니다. 서비스 개선을 위해 사용 횟수와 걸린 시간 같은 숫자만 모으고, 코드와
              질문, 답변 내용은 저장하지 않아요. <a href="#/privacy">자세히 보기</a>
            </p>
          </>
        ) : !running ? (
          <>
            <form onSubmit={submit} noValidate>
              <div className="modes" role="group" aria-label="프로젝트 넣는 방식">
                <button type="button" aria-pressed={mode === "github"} onClick={() => switchMode("github")}>
                  GitHub 주소
                </button>
                <button type="button" aria-pressed={mode === "file"} onClick={() => switchMode("file")}>
                  zip·폴더
                </button>
              </div>

              {mode === "github" ? (
                <>
                  <label htmlFor="repo">GitHub 공개 저장소 주소 (약 50MB까지)</label>
                  <input
                    id="repo"
                    className="field"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="github.com/me/my-project"
                    aria-invalid={!!error}
                  />
                  {error && <p className="error" role="alert">{error}</p>}
                </>
              ) : (
                <div
                  className="drop"
                  data-dragging={dragging}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragging(false);
                    takeZip(e.dataTransfer.files[0]);
                  }}
                >
                  <p>zip 파일을 여기에 끌어 놓거나 골라 주세요.</p>
                  <div className="row">
                    <label className="pick">
                      zip 파일 고르기
                      <input type="file" accept=".zip,application/zip" onChange={(e) => takeZip(e.target.files?.[0])} />
                    </label>
                    <label className="pick">
                      폴더 고르기
                      <input
                        type="file"
                        webkitdirectory=""
                        onChange={(e) => takeFolder(e.target.files)}
                      />
                    </label>
                  </div>
                  <p className="hint">
                    zip은 30MB(압축을 풀면 100MB), 폴더는 100MB까지 올릴 수 있어요. node_modules·.git·dist·.env는
                    빼고 읽습니다.
                  </p>
                  {picked && (
                    <p className="picked">
                      {picked.name}, {mb(picked.size)}
                      {picked.count !== undefined && `, 파일 ${picked.count}개`}
                    </p>
                  )}
                  {error && <p className="error" role="alert">{error}</p>}
                </div>
              )}

              {/* 손님은 분석을 보내지 않으므로 동의는 로그인한 뒤에 받는다 */}
              {user && (
                <label className="agree">
                  <input type="checkbox" checked={agreed} onChange={(e) => agree(e.target.checked)} />
                  분석할 때 코드가 외부 LLM으로 전송되고, 분석이 끝나면 서버에서 바로 삭제된다는 것을 확인했어요.
                </label>
              )}

              {/* 보관에 동의한 사용자에게 프로젝트마다 다시 묻는다. zip과 비공개 저장소는 보관하지 않는다 */}
              {user && canKeep && mode === "github" && (
                <label className="agree">
                  <input type="checkbox" checked={keepTexts} onChange={(e) => setKeepTexts(e.target.checked)} />
                  이 프로젝트에서 하는 질문과 답변을 보관해도 됩니다 (선택, 공개 저장소만). 코드는 보관하지 않아요.
                </label>
              )}

              <button className="primary" type="submit" disabled={!!user && !agreed} aria-describedby="agree-hint">
                분석하기
              </button>
              {user && !agreed && <p id="agree-hint" className="hint">위 안내에 동의하면 분석할 수 있어요.</p>}
              {!user && <p className="hint">분석은 로그인한 뒤에 할 수 있어요. 예시 프로젝트는 로그인 없이 볼 수 있어요.</p>}
            </form>
            <button type="button" className="link example-link" onClick={showExample}>
              예시 프로젝트로 둘러보기
            </button>
            <button className="link tour-link" onClick={replayTour}>
              튜토리얼 보기
            </button>
            {DEV && (
              <div className="row">
                <label className="pick">
                  분석 결과 파일 불러오기 (개발용)
                  <input type="file" accept=".json,application/json" onChange={(e) => loadFile(e.target.files?.[0])} />
                </label>
                {loadError && <p className="error" role="alert">{loadError}</p>}
              </div>
            )}
            <p className="notice">
              분석은 2~3분 걸려요. 지도와 설명, 면접 질문까지 만듭니다. 결과는 탭을 닫거나
              새로고침하면 사라집니다. 서비스 개선을 위해 사용 횟수와 걸린 시간 같은 숫자만 모으고, 코드와 질문, 답변
              내용은 따로 동의한 경우에만 보관해요. <a href="#/privacy">자세히 보기</a>
            </p>
          </>
        ) : (
          <div className="run">
            {queue > 0 ? (
              <p className="queue" aria-live="polite">대기 중 <b>{queue}번째</b>, 앞의 분석이 끝나면 바로 시작해요.</p>
            ) : (
              <ol className="progress" aria-live="polite">
                {STEPS.map((s, i) => (
                  <li key={s} data-state={i < step ? "done" : i === step ? "now" : "wait"}>
                    {s}
                  </li>
                ))}
              </ol>
            )}
            <p className="hint">분석 중에 탭을 닫거나 새로고침하면 처음부터 다시 해야 해요.</p>
            {confirming ? (
              <div className="cancel-confirm" role="alert">
                <p>취소하면 서버에 올린 코드를 지워요. 다시 분석하려면 처음부터 기다려야 해요.</p>
                <div className="row">
                  <button type="button" className="cancel" onClick={cancel}>분석 취소하기</button>
                  <button type="button" className="link" onClick={() => setConfirming(false)}>계속 분석</button>
                </div>
              </div>
            ) : (
              <button type="button" className="cancel" onClick={() => setConfirming(true)}>분석 취소</button>
            )}
          </div>
        )}
      </div>

      <dialog ref={ask} className="confirm" aria-labelledby="ask-login-title">
        <h2 id="ask-login-title">로그인하면 내 프로젝트를 분석할 수 있어요</h2>
        <p>
          {mode === "github"
            ? "입력한 주소는 로그인한 뒤에도 그대로 남아 있어요."
            : "zip·폴더는 로그인한 뒤 다시 골라 주세요."}{" "}
          예시 프로젝트는 로그인 없이 바로 볼 수 있어요.
        </p>
        <div className="row">
          <button type="button" className="cancel" onClick={() => { ask.current?.close(); showExample(); }}>예시로 먼저 보기</button>
          <a className="primary" href="#/login" onClick={() => ask.current?.close()}>로그인하고 분석하기</a>
        </div>
      </dialog>

      {/* 진행 중인 단계에 해당하는 층을 강조한다, 마지막 두 단계는 맨 아래 층 */}
      <div className="strata" aria-hidden="true">
        {LAYERS.map((name, i) => (
          <div key={name} data-now={step >= 0 && queue === 0 && Math.min(step, 2) === i ? "" : undefined}>
            {name}
          </div>
        ))}
      </div>
    </main>
  );
}
