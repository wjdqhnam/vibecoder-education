import { trail } from "./data";
import type { CodeNote, Evidence } from "../types";

export type Visual =
  | { kind: "sequence"; actors: string[]; messages: { from: number; to: number; text: string; tone?: "bad" | "ok" }[] }
  | { kind: "compare"; rows: { label: string; value: number; tone: "bad" | "ok" }[]; unit: string }
  | { kind: "flow"; items: string[]; active: number };

export type Step = {
  say: string;
  /** 이 설명을 할 때 열어야 하는 화면 */
  path: string[];
  lines?: [number, number];
  block?: string;
  spot?: "explain" | "questions";
  visual?: Visual;
  /** 서버가 답한 설명의 근거 */
  evidence?: Evidence[];
};

export type Answer = { title: string; steps: Step[]; yourTurn?: string };

export type Context = { path: string[]; note: CodeNote | null };

/* ── 미리 준비한 답변 ── */

const join = ["api", "join"];
const actors = ["요청 A", "데이터베이스", "요청 B"];
const race = [
  { from: 0, to: 1, text: "인원 조회: 9명 / 10명" },
  { from: 2, to: 1, text: "인원 조회: 9명 / 10명" },
  { from: 0, to: 1, text: "참여자 저장", tone: "ok" as const },
  { from: 2, to: 1, text: "참여자 저장", tone: "bad" as const },
];
const guarded = [...race.slice(0, 3), { from: 1, to: 2, text: "충돌 감지, B는 실패", tone: "bad" as const }];

const concurrency: Answer = {
  title: "두 명이 동시에 참여를 누르면",
  yourTurn: "정원이 1자리 남았을 때 두 명이 동시에 누르면 어떻게 되는지, 본인 말로 설명해 보세요.",
  steps: [
    {
      say: "정원이 열 명인데 아홉 명이 있다고 해 볼게요. 요청 A와 B가 거의 동시에 인원을 조회하면, 둘 다 아홉 명으로 읽습니다.",
      path: join,
      lines: [12, 18],
      visual: { kind: "sequence", actors, messages: race.slice(0, 2) },
    },
    {
      say: "보호 장치가 없다면 둘 다 정원 확인을 통과해서 저장합니다. 결과는 열한 명, 정원 초과입니다. 이것이 경쟁 상태입니다.",
      path: join,
      lines: [17, 22],
      visual: { kind: "sequence", actors, messages: race },
    },
    {
      say: "그래서 이 코드는 격리 수준을 Serializable로 설정했습니다. 데이터베이스가 충돌을 감지해 한쪽 트랜잭션을 실패시킵니다.",
      path: join,
      lines: [24, 24],
      visual: { kind: "sequence", actors, messages: guarded },
    },
    {
      say: "면접에서는 한계까지 말하면 좋습니다. 실패한 요청을 재시도하는 처리가 아직 없다는 점입니다.",
      path: join,
      spot: "explain",
      visual: { kind: "sequence", actors, messages: guarded },
    },
  ],
};

const feed = ["web", "feed"];
const nPlusOne: Answer = {
  title: "N+1 문제",
  yourTurn: "N+1 문제가 무엇이고 이 화면에서 어떻게 피했는지 설명해 보세요.",
  steps: [
    {
      say: "모임 목록을 먼저 가져오고, 모임마다 인원수를 따로 조회하면 어떻게 될까요? 모임이 스무 개면 쿼리가 스물한 번 나갑니다. 이것이 N+1 문제입니다.",
      path: feed,
      lines: [7, 11],
      visual: { kind: "compare", unit: "번", rows: [{ label: "하나씩 조회", value: 21, tone: "bad" }] },
    },
    {
      say: "이 코드는 include 안의 count를 써서 인원수를 목록 조회와 함께 가져옵니다. 모임 수만큼 쿼리가 늘어나지 않습니다.",
      path: feed,
      lines: [10, 10],
      visual: {
        kind: "compare",
        unit: "번",
        rows: [
          { label: "하나씩 조회", value: 21, tone: "bad" },
          { label: "함께 조회", value: 1, tone: "ok" },
        ],
      },
    },
  ],
};

const oauth = ["auth", "oauth"];
const flow = ["GitHub으로 이동", "사용자 동의", "일회용 코드 받기", "토큰으로 교환", "세션 저장"];
const login: Answer = {
  title: "로그인이 처리되는 순서",
  yourTurn: "GitHub 로그인 흐름을 처음부터 끝까지 설명해 보세요.",
  steps: [
    { say: "로그인 버튼을 누르면 사용자를 GitHub으로 보냅니다.", path: oauth, lines: [3, 3], visual: { kind: "flow", items: flow, active: 0 } },
    { say: "사용자가 GitHub에서 동의합니다. 비밀번호는 우리 서버를 거치지 않습니다.", path: oauth, lines: [3, 3], visual: { kind: "flow", items: flow, active: 1 } },
    { say: "GitHub은 우리 콜백 주소로 일회용 코드를 돌려줍니다.", path: oauth, lines: [1, 3], visual: { kind: "flow", items: flow, active: 2 } },
    { say: "서버는 그 코드와 클라이언트 시크릿으로 액세스 토큰을 받아 사용자 정보를 읽습니다.", path: oauth, lines: [1, 3], visual: { kind: "flow", items: flow, active: 3 } },
    { say: "마지막으로 세션을 데이터베이스에 저장합니다. 쿠키에는 세션 식별자만 담깁니다.", path: oauth, lines: [4, 4], visual: { kind: "flow", items: flow, active: 4 } },
  ],
};

/* ── 지금 보는 화면으로 만드는 답변 ── */

function explainScreen(path: string[]): Answer {
  const nodes = trail(path);
  const node = nodes[nodes.length - 1];
  const steps: Step[] = [{ say: "지금 보고 있는 화면은 " + node.name + "입니다. " + node.summary, path }];

  node.children?.forEach((c) => steps.push({ say: c.name + ". " + c.summary, path, block: c.id }));
  node.code?.notes.forEach((n) => steps.push({ say: n.title + ". " + n.body, path, lines: [n.from, n.to] }));
  steps.push({ say: "면접에서는 이렇게 말해 보세요. " + node.pitch, path, spot: "explain" });

  return { title: node.name + " 화면 설명", steps, yourTurn: node.questions[0]?.q };
}

function explainLine(path: string[], note: CodeNote): Answer {
  const node = trail(path).at(-1)!;
  const where = note.from === note.to ? note.from + "행" : note.from + "행부터 " + note.to + "행";
  return {
    title: where + ": " + note.title,
    yourTurn: node.questions[0]?.q,
    steps: [{ say: "지금 선택한 곳은 " + where + "입니다. " + note.body, path, lines: [note.from, note.to] }],
  };
}

/** 시연용: 단어를 보고 준비된 답변을 고른다. 맞는 것이 없으면 null. */
export function findAnswer(question: string, ctx: Context): Answer | null {
  const q = question.toLowerCase().replace(/\s/g, "");
  if (/동시|두명|정원|트랜잭션|격리|경쟁/.test(q)) return concurrency;
  if (/n\+1|n플러스|엔플러스|쿼리/.test(q)) return nPlusOne;
  if (/로그인|인증|oauth|오어스|세션/.test(q)) return login;
  if (ctx.note && /이줄|이코드|이부분|선택한/.test(q)) return explainLine(ctx.path, ctx.note);
  if (/이화면|여기|지금|이거|이부분/.test(q)) return explainScreen(ctx.path);
  return null;
}

export function suggestions(ctx: Context): string[] {
  const here = ctx.note ? ["이 줄은 뭐 하는 거야?", "이 화면 설명해 줘"] : ["이 화면 설명해 줘"];
  return [...here, "두 명이 동시에 참여하면 어떻게 돼?", "N+1 문제가 뭐야?", "로그인은 어떤 순서야?"];
}
