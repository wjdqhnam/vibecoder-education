"use client";

import { useState } from "react";
import { track } from "@/lib/track";

const REASONS = [
  { id: "wrong", label: "내용이 틀림" },
  { id: "vague", label: "뜻이 모호함" },
  { id: "hard", label: "너무 어려움" },
  { id: "slow", label: "너무 느림" },
  { id: "other", label: "그 밖" },
] as const;

/** 도움이 됐는지 묻는다. 글은 받지 않고 고른 값만 보낸다. */
export function Thumbs({ target }: { target: "ask" | "evaluate" }) {
  const [state, setState] = useState<"ask" | "why" | "done">("ask");

  if (state === "done") return <p className="thumbs" role="status">알려 주셔서 고마워요.</p>;
  if (state === "why")
    return (
      <div className="thumbs">
        <span>어떤 점이 아쉬웠나요?</span>
        {REASONS.map((r) => (
          <button key={r.id} type="button" onClick={() => { track("feedback", { target, up: false, reason: r.id }); setState("done"); }}>
            {r.label}
          </button>
        ))}
      </div>
    );
  return (
    <div className="thumbs">
      <span>도움이 됐나요?</span>
      <button type="button" onClick={() => { track("feedback", { target, up: true }); setState("done"); }}>도움 됨</button>
      <button type="button" onClick={() => setState("why")}>아쉬움</button>
    </div>
  );
}
