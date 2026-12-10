import { API_BASE } from "./api";

/** 서버가 받는 사용 지표. 숫자와 정해진 코드만 보낸다. 형식은 docs/specs/api.md */
type Events = {
  tour_start: Record<string, never>;
  tour_step: { step: number };
  tour_end: { step: number; finished: boolean };
  example_open: Record<string, never>;
  pdf_export: Record<string, never>;
  result_load: Record<string, never>;
  interview_done: { items: number; hit: number; total: number };
  interview_item: { slot: number; points: number; hit: number; first: number; dontknow: boolean; fallback: boolean; follow: boolean };
  visit: { returning: boolean };
  feedback: { target: "ask" | "evaluate"; up: boolean; reason?: "wrong" | "vague" | "hard" | "slow" | "other" };
};

/** 실패해도 화면에는 영향을 주지 않는다. */
export function track<K extends keyof Events>(kind: K, props: Events[K]) {
  fetch(`${API_BASE}/api/events`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, props }),
    keepalive: true,
  }).catch(() => {});
}
