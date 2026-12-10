import type { MapNode } from "@/lib/types";
import { allNodes } from "@/lib/mock/data";

// 분석 결과에 위치가 없으면 격자로 고르게 펼친다 (가장자리 20~80% 안쪽)
function autoPos(i: number, n: number) {
  const cols = Math.ceil(Math.sqrt(n));
  const rows = Math.ceil(n / cols);
  const at = (k: number, len: number) => (len === 1 ? 50 : 20 + (k * 60) / (len - 1));
  return { x: at(i % cols, cols), y: at(Math.floor(i / cols), rows) };
}

export function Diagram({
  node,
  known,
  focus,
  onOpen,
}: {
  node: MapNode;
  known: Set<string>;
  focus?: string;
  onOpen: (id: string) => void;
}) {
  const children = node.children ?? [];
  const byId = new Map(children.map((c) => [c.id, c]));
  const pos = new Map(children.map((c, i) => [c.id, c.pos ?? autoPos(i, children.length)]));
  const edges = (node.edges ?? []).filter((e) => byId.has(e.from) && byId.has(e.to));

  return (
    <div className="diagram" data-count={children.length}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {edges.map((e) => {
          const a = pos.get(e.from)!;
          const b = pos.get(e.to)!;
          return <line key={e.from + e.to + e.label} x1={a.x} y1={a.y} x2={b.x} y2={b.y} vectorEffect="non-scaling-stroke" />;
        })}
      </svg>

      {edges.map((e) => {
        const a = pos.get(e.from)!;
        const b = pos.get(e.to)!;
        return (
          <span
            key={e.from + e.to + e.label}
            className="edge-label"
            style={{ left: (a.x + b.x) / 2 + "%", top: (a.y + b.y) / 2 + "%" }}
          >
            {e.label}
          </span>
        );
      })}

      {children.map((c) => {
        const qs = allNodes(c).flatMap((n) => n.node.questions);
        const done = qs.filter((q) => known.has(q.id)).length;
        return (
          <button
            key={c.id}
            className="block"
            data-id={c.id}
            data-focus={focus === c.id}
            style={{ left: pos.get(c.id)!.x + "%", top: pos.get(c.id)!.y + "%" }}
            onClick={() => onOpen(c.id)}
          >
            <strong>{c.name}</strong>
            <span className="tech">{c.tech}</span>
            <span className="desc">{c.summary}</span>
            <span className="meter">
              <i style={{ width: (qs.length ? done / qs.length : 0) * 100 + "%" }} />
            </span>
            <span className="count">
              질문 {qs.length}개 중 {done}개 준비됨
            </span>
          </button>
        );
      })}

      {edges.length > 0 && (
        <ul className="edge-list">
          {edges.map((e) => (
            <li key={e.from + e.to + e.label}>
              {byId.get(e.from)!.name} → {byId.get(e.to)!.name}: {e.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
