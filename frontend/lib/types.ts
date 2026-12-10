/** 설명의 근거가 되는 저장소의 파일과 줄 */
export type Evidence = { path: string; startLine: number; endLine: number };

export type Question = {
  id: string;
  q: string;
  /** 흔히 나오는 얕은 답변 */
  weak: string;
  /** 현업자가 납득하는 답변 */
  strong: string;
  followUp?: string;
  evidence?: Evidence[];
  /** 근거 없이 추정한 내용 */
  inferred?: boolean;
};

export type CodeNote = {
  from: number;
  to: number;
  title: string;
  body: string;
};

export type CodeBlock = {
  path: string;
  startLine: number;
  source: string;
  notes: CodeNote[];
};

// guessed: 코드에서 직접 호출을 확인하지 못한 연결
export type Edge = { from: string; to: string; label: string; guessed?: boolean };

/** 첫 화면의 큰 구조. layer는 1 화면, 2 서버, 3 저장소와 외부 서비스 */
export type Architecture = {
  parts: { id: string; layer: number; name: string; tech: string; summary: string }[];
  links: { from: string; to: string; label: string }[];
};

export type MapNode = {
  id: string;
  name: string;
  tech: string;
  summary: string;
  /** 면접에서 그대로 말할 수 있는 설명 */
  pitch: string;
  why?: { choice: string; alternative: string; limit: string };
  /** 부모 지도 위의 위치 (0~100), 없으면 자동 배치 */
  pos?: { x: number; y: number };
  children?: MapNode[];
  edges?: Edge[];
  code?: CodeBlock;
  /** 기능에서 데이터가 한 번 출발해 도착할 때까지의 묶음. steps는 하위 노드 id */
  segments?: { from: string; to: string; steps: string[]; failure?: boolean }[];
  /** 단계가 받고 넘기는 데이터와, 실패·예외로 갈라지는 곳 */
  io?: { receives: string; passes: string; branches: string[] };
  /** 하위 노드가 실행 순서인 기능 */
  flow?: boolean;
  /** 최상위 노드에만 있다 */
  architecture?: Architecture;
  questions: Question[];
  evidence?: Evidence[];
  inferred?: boolean;
};

export type ErdField = { name: string; type: string; key?: "PK" | "FK" };
export type ErdTable = { name: string; fields: ErdField[]; path?: string[] };
// guessed: 스키마에 관계가 선언되지 않아 이름으로 추정한 관계
export type ErdRelation = { from: string; to: string; label: string; guessed?: boolean };
export type Erd = { tables: ErdTable[]; relations: ErdRelation[] } | null;

export type FlowStep = { kind: "action" | "function" | "data" | "screen"; title: string; detail: string; path?: string[] };
export type Flow = { name: string; steps: FlowStep[] };

/** 면접관 모드에서 묻는 질문 하나. 형식은 docs/specs/api.md의 InterviewItem */
export type InterviewItem = {
  questionId: string;
  /** 그 질문이 있는 노드까지의 id (root 제외) */
  path: string[];
  points: { label: string; why: string; follow: string; keywords: string[] }[];
};

export type Me = { id: string; name: string; provider: "github" | "google" | "kakao"; githubRepoAccess: boolean; admin: boolean };

/** 서버가 코드를 보관하지 않아, 질문과 판정 요청에 관련 코드를 함께 보낸다 */
export type Source = { path: string; startLine: number; source: string };

export type AskRequest = {
  /** 질문과 답변을 보관해도 된다고 사용자가 골랐는지 (선택 동의) */
  store?: boolean;
  question: string;
  path: string[];
  note: CodeNote | null;
  sources: Source[];
  allowGuess: boolean;
  candidates: { questionId: string; q: string }[];
};

export type AskResponse = {
  status: "matched" | "answered" | "guess" | "noEvidence";
  answer: {
    title: string;
    steps: { say: string; path: string[]; lines?: [number, number]; evidence?: Evidence[] }[];
    yourTurn?: string;
  } | null;
  matchedQuestionId: string | null;
};

export type EvaluateRequest = {
  store?: boolean;
  question: string;
  points: { label: string; why: string }[];
  answer: string;
  sources: Source[];
};

export type EvaluateResponse = {
  results: {
    verdict: "used" | "mentioned" | "notUsed";
    hit: boolean;
    quote: string | null;
    reason: string;
    evidence: Evidence[];
  }[];
  followUp: string | null;
};

/** 선택 동의. 기본은 둘 다 꺼짐 */
export type Consent = { keepText: boolean; training: boolean };

/** GET /api/admin/summary. 숫자만 온다. 표본이 적은 항목은 "5건 미만 합계"로 합쳐져 온다 */
type Count<K extends string> = { [key in K]: string } & { count: number };
type LlmRow = { calls: number; failed: number; retries: number; inputTokens: number; outputTokens: number; cost: number; avgMs: number | null };
export type AdminOverview = {
  analyses: number; successRate: number | null; avgSeconds: number | null; cost: number; limits: number; queueMax: number;
};
export type AdminSummary = {
  days: number;
  minSamples: number;
  warnings: string[];
  overview: AdminOverview;
  previous: AdminOverview;
  costToday: number;
  costLimit: number;
  consents: { keepText: number; training: number; texts: number };
  daily: { day: string; analyses: number; logins: number; asks: number; evaluations: number; tours: number; cost: number }[];
  analysis: {
    total: number; done: number; failed: number; canceled: number;
    avgSeconds: number | null; p50Seconds: number | null; p95Seconds: number | null; avgWaitSeconds: number | null;
    github: number; zip: number; private: number;
    failedSteps: Count<"step">[]; failures: Count<"reason">[]; files: Count<"bucket">[]; sizes: Count<"bucket">[];
    avgFeatures: number | null; avgQuestions: number | null; provenShare: number | null;
  };
  repos: {
    languages: { lang: string; repos: number; share: number }[];
    tags: Count<"tag">[];
    unsupported: { ext: string; repos: number; files: number }[];
  };
  llm: LlmRow & { byLabel: (LlmRow & { label: string })[]; byEffort: (LlmRow & { effort: string })[]; statuses: Count<"status">[] };
  quality: { quoteMatch: number | null; provenShare: number | null; guessShare: number | null; refusals: Count<"status">[] };
  interview: {
    evaluations: number; failed: number; avgMs: number | null; hitRate: number | null;
    sessions: number; sessionHitRate: number | null; fallbackRate: number | null; dontKnowRate: number | null;
    followUps: number; followUpGain: number | null;
    items: { slot: number; answers: number; hitRate: number | null; level: "easy" | "hard" | "" }[];
  };
  ask: { total: number; avgMs: number | null; byStatus: Count<"status">[]; topics: { topic: string; count: number; noEvidence: number }[] };
  feedback: { target: string; up: number; down: number; reasons: Count<"reason">[] }[];
  journey: {
    tourStarts: number; tourFinished: number; tourExits: Count<"step">[];
    exampleOpens: number; logins: number; loginFailures: number; pdfExports: number; resultLoads: number;
    visits: number; returnRate: number | null;
  };
  operations: { limits: Count<"reason">[]; queueMax: number; errors: Count<"reason">[] };
};
export type AdminAudit = { at: string; actor: string; action: string };
export type AdminNote = { id: number; at: string; area: string; text: string; done: boolean; actor: string };
/** needsApproval: 등록된 관리자가 둘 이상이라, 올린 변경을 다른 관리자가 승인해야 반영된다 */
export type AdminSettings = {
  values: Record<string, string>; canEdit: boolean; needsApproval: boolean;
  pending: { name: string; value: string; actor: string }[];
};
