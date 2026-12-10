import type { Erd as ErdData } from "@/lib/types";

export function Erd({ data, go }: { data: ErdData; go: (path: string[]) => void }) {
  if (!data) return <p className="empty-note">DB 정의를 찾지 못했어요. Prisma 스키마 같은 DB 정의 파일이 있어야 ERD를 그립니다.</p>;

  return (
    <section className="erd" aria-label="ERD">
      <div className="erd-tables">
        {data.tables.map((t) => (
          <article className="erd-table" key={t.name}>
            <h3>
              {t.path ? (
                <button type="button" className="link" onClick={() => go(t.path!)}>{t.name}</button>
              ) : (
                t.name
              )}
            </h3>
            <ul>
              {t.fields.map((f) => (
                <li key={f.name}>
                  <code>{f.name}</code>
                  <small>{f.type}</small>
                  {f.key && <b className={"key key-" + f.key.toLowerCase()}>{f.key}</b>}
                </li>
              ))}
            </ul>
          </article>
        ))}
      </div>
      <h3>관계</h3>
      <ul className="erd-relations">
        {data.relations.map((r) => (
          <li key={r.from + r.to + r.label} data-guessed={!!r.guessed}>
            <b>{r.from}</b> 에서 <b>{r.to}</b>로: {r.label}
            {r.guessed && <span className="guess">추정</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}
