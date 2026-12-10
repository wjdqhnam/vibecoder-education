"""화면 이벤트 기록과 관리자 화면: 집계, 설정, 기록, 내보내기. 관리자가 한 일은 모두 감사 로그에 남긴다."""
import time
from collections.abc import Callable, Mapping
from typing import Any

from apps.admin.app.ports.output import MetricsStore
from apps.admin.domain import summary as rules

AUDIT_LIMIT = 100
COST_WARNING_SHARE = 0.8
PENDING = "pending:"  # 승인을 기다리는 설정 변경을 같은 표에 이 이름으로 둔다


class AdminService:
    def __init__(self, store: MetricsStore, clock: Callable[[], float] = time.monotonic) -> None:
        self._store = store
        self._clock = clock
        self._rate = rules.RateLimit()

    def track(self, kind: str, props: Mapping[str, Any], client: str) -> None:
        self._rate.take(client, self._clock())
        self._store.record(kind, rules.client_event(kind, props))

    def summary(self, days: int, actor: str) -> dict[str, Any]:
        days = days if days in rules.PERIODS else rules.PERIODS[0]
        self._store.audit(actor, f"summary:{days}")
        data = rules.summarize(
            self._store.events(days), days, self._store.events(days, skip=days), self._store.prices()
        )
        data["consents"] = self._store.consents()
        cap, today = self._cost_cap(), round(self._store.cost_today(), 4)
        data["costToday"] = today
        data["costLimit"] = cap
        if cap > 0 and today >= cap * COST_WARNING_SHARE:
            data["warnings"].insert(0, f"오늘 LLM 비용이 ${today:.2f}로 하루 상한 ${cap:.2f}의 80%를 넘었습니다.")
        return data

    def _cost_cap(self) -> float:
        try:
            return float(self._store.settings().get("daily_cost_limit") or 0)
        except ValueError:
            return 0.0

    # 설정

    def needs_approval(self) -> bool:
        """등록된 관리자가 둘 이상이면, 한 사람이 올린 변경을 다른 사람이 승인해야 반영한다."""
        return len(self._store.owners()) >= 2

    def settings(self, actor: str | None = None) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
        """(지금 값, 승인을 기다리는 (이름, 값, 올린 사람))."""
        if actor:
            self._store.audit(actor, "settings:view")
        values, pending = {}, []
        for name, value in self._store.settings().items():
            if name.startswith(PENDING):
                stored, _, who = value.rpartition("|")
                pending.append((name.removeprefix(PENDING), stored, who))
            else:
                values[name] = value
        return values, sorted(pending)

    def change_setting(self, name: str, value: Any, actor: str) -> None:
        stored = rules.setting(name, value)
        if self.needs_approval():
            self._store.set_setting(PENDING + name, f"{stored}|{actor}")
            self._store.audit(actor, f"setting:request:{name}={stored}")
        else:
            self._store.set_setting(name, stored)
            self._store.audit(actor, f"setting:{name}={stored}")

    def approve_setting(self, name: str, actor: str) -> None:
        """올린 사람이 아닌 관리자가 승인하면 반영한다."""
        stored, who = self._pending(name)
        if who == actor:
            raise rules.InvalidSetting("자기가 올린 변경은 다른 관리자가 승인해야 합니다.")
        self._store.set_setting(name, stored)
        self._store.delete_setting(PENDING + name)
        self._store.audit(actor, f"setting:approve:{name}={stored}")

    def reject_setting(self, name: str, actor: str) -> None:
        """승인을 기다리는 변경을 버린다. 올린 사람도 취소할 수 있다."""
        stored, _ = self._pending(name)
        self._store.delete_setting(PENDING + name)
        self._store.audit(actor, f"setting:reject:{name}={stored}")

    def _pending(self, name: str) -> tuple[str, str]:
        for pending_name, stored, who in self.settings()[1]:
            if pending_name == name:
                return stored, who
        raise rules.InvalidSetting("승인을 기다리는 변경이 없습니다.")

    # 기록: 제한값 조정 제안, 파서 추가 대상, 검토할 항목 등

    def notes(self) -> list[tuple[int, float, str, str, bool, str]]:
        return self._store.notes()

    def add_note(self, area: str, text: str, actor: str) -> None:
        self._store.add_note(actor, area, rules.note(area, text))
        self._store.audit(actor, f"note:add:{area}")

    def finish_note(self, note_id: int, done: bool, actor: str) -> bool:
        changed = self._store.set_note_done(note_id, done)
        if changed:
            self._store.audit(actor, f"note:{'done' if done else 'reopen'}:{note_id}")
        return changed

    # 감사 로그와 내보내기

    def audits(self, actor: str) -> list[tuple[float, str, str]]:
        self._store.audit(actor, "audit:view")
        return self._store.audits(AUDIT_LIMIT)

    def export(self, days: int, actor: str) -> str:
        """날짜와 종류별 개수를 CSV로. 숫자만 들어 있다."""
        days = days if days in rules.PERIODS else rules.PERIODS[0]
        self._store.audit(actor, f"export:csv:{days}")
        lines = ["day,kind,count"] + [f"{day},{kind},{count}" for day, kind, count in self._store.daily_counts(days)]
        return "\n".join(lines) + "\n"
