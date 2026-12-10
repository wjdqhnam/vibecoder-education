import { api } from "./api";
import { parseMap, type Result } from "./loadResult";

// 형식은 docs/specs/api.md의 AnalysisJob
export type AnalysisJob = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  queuePosition: number | null;
  step: number;
  error: string | null;
  result: { map: unknown; interview?: unknown } | null;
};

export type Project = { kind: "github"; url: string } | { kind: "zip"; name: string; data: Blob };

const POLL_MS = 1500;

export function submitProject(project: Project): Promise<AnalysisJob> {
  if (project.kind === "github") {
    return api<AnalysisJob>("/api/analyses", { method: "POST", body: JSON.stringify({ sourceUrl: project.url }) });
  }
  const form = new FormData();
  form.append("file", project.data, project.name);
  return api<AnalysisJob>("/api/analyses/upload", { method: "POST", body: form });
}

export const cancelAnalysis = (id: string) => api<void>(`/api/analyses/${id}`, { method: "DELETE" });

/** 끝날 때까지 상태를 묻는다. 그만두라는 신호가 오면 null. */
export async function waitForMap(
  job: AnalysisJob,
  onChange: (job: AnalysisJob) => void,
  stopped: () => boolean
): Promise<Result | null> {
  let current = job;
  while (!stopped()) {
    onChange(current);
    if (current.status === "failed") throw new Error(current.error ?? "분석하지 못했어요.");
    if (current.status === "done") return parseMap(current.result);
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    if (stopped()) break;
    current = await api<AnalysisJob>(`/api/analyses/${job.id}`);
  }
  return null;
}
