"use client";

import { useRef, useState } from "react";
import type { User } from "./Login";
import type { Consent } from "@/lib/types";
import { api } from "@/lib/api";
import { ConsentFields } from "./ConsentFields";

export function UserMenu({
  user, onLogout, onLeave, consent, onConsent,
}: {
  user: User; onLogout: () => void; onLeave: () => void; consent: Consent; onConsent: (next: Consent) => void;
}) {
  const data = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(consent);
  const [saveError, setSaveError] = useState("");

  function save() {
    api<Consent>("/api/me/consent", { method: "PUT", body: JSON.stringify(draft) })
      .then((saved) => { onConsent(saved); data.current?.close(); })
      .catch((e) => setSaveError(e instanceof Error ? e.message : "저장하지 못했어요."));
  }

  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  return (
    <div className="user-menu">
      <button type="button" className="head-login" aria-expanded={open} onClick={() => setOpen(!open)}>
        {user.nickname}
      </button>
      {open && (
        <ul className="user-pop">
          <li><small>{user.provider} 계정</small></li>
          {user.admin && <li><a href="#/admin" onClick={() => setOpen(false)}>관리자 페이지</a></li>}
          <li><button type="button" onClick={() => { setOpen(false); setDraft(consent); setSaveError(""); data.current?.showModal(); }}>데이터 설정</button></li>
          {/* 로그아웃해도 화면의 분석 결과를 지울지는 팀 미결, 지금은 그대로 둔다 */}
          <li><button type="button" onClick={() => { setOpen(false); onLogout(); }}>로그아웃</button></li>
          <li><button type="button" className="danger" onClick={() => { setOpen(false); dialog.current?.showModal(); }}>탈퇴하기</button></li>
        </ul>
      )}
      <dialog ref={data} className="confirm consent" aria-labelledby="consent-title">
        <h2 id="consent-title">데이터 설정</h2>
        <ConsentFields value={draft} onChange={setDraft} />
        {consent.keepText && !draft.keepText && <p className="hint">저장하면 그동안 보관한 질문과 답변을 바로 지웁니다.</p>}
        {saveError && <p className="error" role="alert">{saveError}</p>}
        <div className="row">
          <button type="button" className="cancel" onClick={() => data.current?.close()}>취소</button>
          <button type="button" className="primary" onClick={save}>저장</button>
        </div>
      </dialog>
      <dialog ref={dialog} className="confirm" aria-labelledby="withdraw-title">
        <h2 id="withdraw-title">탈퇴하면 계정 정보가 삭제됩니다</h2>
        <p>되돌릴 수 없습니다. 분석 결과는 원래 서버에 남지 않고, 보관에 동의해 남긴 질문과 답변도 함께 지웁니다.</p>
        <div className="row">
          <button type="button" className="cancel" onClick={() => dialog.current?.close()}>취소</button>
          <button type="button" className="primary danger-fill" onClick={() => { dialog.current?.close(); onLeave(); }}>탈퇴하기</button>
        </div>
      </dialog>
    </div>
  );
}
