"use client";

import { useState } from "react";
import { CodeView } from "./CodeView";
import type { CodeNote, MapNode } from "@/lib/types";

/** 기능 하나에서 데이터가 움직이는 길. 왼쪽에서 단계를 고르면 오른쪽에 데이터와 코드가 보인다. */
export function Trace({ feature, onSelect }: { feature: MapNode; onSelect: (note: CodeNote) => void }) {
  const steps = feature.children ?? [];
  const [index, setIndex] = useState(0);
  const step = steps[index];
  if (!step) return null;
  const at = (id: string) => steps.findIndex((s) => s.id === id);
  // 성공 흐름과 실패 흐름은 번호를 따로 매긴다
  const failed = new Set(feature.segments?.filter((g) => g.failure).flatMap((g) => g.steps));
  const path = steps.filter((s) => failed.has(s.id) === failed.has(step.id));
  const place = path.indexOf(step);
  const number = (s: MapNode) => steps.filter((x) => failed.has(x.id) === failed.has(s.id)).indexOf(s) + 1;
  const label = (s: MapNode) => (failed.has(s.id) ? "실패 " : "") + number(s);
  const guessed = (id: string) => feature.edges?.some((e) => e.to === id && e.guessed);
  const file = (s: MapNode) => s.code?.path.split("/").pop();

  return (
    <section className="trace">
      <nav aria-label="데이터가 움직이는 순서">
        {feature.segments?.map((segment, n) => (
          <div className="leg" key={n} data-failure={segment.failure}>
            {segment.failure && !feature.segments?.[n - 1]?.failure && <p className="leg-failure">실패했을 때</p>}
            <h3>
              {segment.from} <span aria-label="에서">→</span> {segment.to}
            </h3>
            <ol>
              {segment.steps.map((id) => {
                const i = at(id);
                const s = steps[i];
                return (
                  s && (
                    <li key={id}>
                      <button type="button" aria-current={i === index ? "step" : undefined} onClick={() => setIndex(i)}>
                        <b>{number(s)}</b>
                        <span>
                          {s.name}
                          <small>{file(s)}</small>
                        </span>
                        {guessed(id) && <i title="앞 단계에서 이어지는 호출을 코드에서 직접 확인하지 못했어요">추정</i>}
                      </button>
                    </li>
                  )
                );
              })}
            </ol>
          </div>
        ))}
      </nav>

      <div className="trace-step">
        <h2>
          {label(step)}. {step.name}
        </h2>
        {step.io && (
          <dl className="io">
            <dt>받음</dt>
            <dd>{step.io.receives}</dd>
            <dt>처리</dt>
            <dd>{step.summary}</dd>
            <dt>넘김</dt>
            <dd>{step.io.passes}</dd>
            {step.io.branches.length > 0 && (
              <>
                <dt>갈림길</dt>
                <dd>
                  {step.io.branches.map((b) => (
                    <p key={b}>{b}</p>
                  ))}
                </dd>
              </>
            )}
          </dl>
        )}
        {step.code && <CodeView key={"code-" + step.id} code={step.code} onSelect={onSelect} />}
        <div className="step-move">
          <button type="button" disabled={place === 0} onClick={() => setIndex(at(path[place - 1].id))}>
            이전 단계
          </button>
          <span>
            {failed.has(step.id) ? "실패 흐름" : "흐름"} {path.length}단계 중 {place + 1}
          </span>
          <button type="button" disabled={place === path.length - 1} onClick={() => setIndex(at(path[place + 1].id))}>
            다음 단계
          </button>
        </div>
      </div>
    </section>
  );
}
