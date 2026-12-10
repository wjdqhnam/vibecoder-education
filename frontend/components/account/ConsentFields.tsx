"use client";

import type { Consent } from "@/lib/types";

/** 선택 동의 두 가지. 기본은 꺼져 있고, 동의하지 않아도 서비스는 똑같이 쓴다. */
export function ConsentFields({ value, onChange }: { value: Consent; onChange: (next: Consent) => void }) {
  return (
    <>
      <label className="agree">
        <input
          type="checkbox"
          checked={value.keepText}
          onChange={(e) => onChange({ keepText: e.target.checked, training: e.target.checked && value.training })}
        />
        <span>
          질문과 답변 보관에 동의합니다 (선택). 서비스 품질을 높이기 위해 질문, 답변, 판정 결과를 저장합니다. 코드와
          저장소 이름은 저장하지 않고, 공개 저장소에서 프로젝트마다 다시 고를 수 있습니다.
        </span>
      </label>
      <label className="agree">
        <input
          type="checkbox"
          checked={value.training}
          disabled={!value.keepText}
          onChange={(e) => onChange({ ...value, training: e.target.checked })}
        />
        <span>보관한 질문과 답변을 바이브온의 AI 모델을 개선하고 학습시키는 데 써도 됩니다 (선택). 바이브온 밖의 다른 회사에는 제공하지 않습니다.</span>
      </label>
      <small className="hint">
        동의하지 않아도 서비스는 똑같이 이용할 수 있어요. 언제든 메뉴의 “데이터 설정”에서 철회할 수 있고, 철회하면
        보관한 내용을 바로 지웁니다. 철회하지 않아도 1년이 지나면 지웁니다. <a href="#/privacy">무엇을 모으는지 보기</a>
      </small>
    </>
  );
}
