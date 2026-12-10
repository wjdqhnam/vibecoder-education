from typing import Any

from apps.admin.app.ports.output import MetricsStore
from core import consent, metrics
from core.config import get_settings


class CoreMetrics(MetricsStore):
    def record(self, kind: str, props: dict[str, Any]) -> None:
        metrics.record(kind, **props)

    def events(self, days: int, skip: int = 0) -> list[tuple[str, str, dict[str, Any]]]:
        return metrics.events(days, skip)

    def daily_counts(self, days: int) -> list[tuple[str, str, int]]:
        return metrics.daily_counts(days)

    def prices(self) -> tuple[float, float]:
        settings = get_settings()
        return settings.llm_input_price, settings.llm_output_price

    def cost_today(self) -> float:
        return metrics.cost_today()

    def consents(self) -> dict[str, int]:
        return consent.counts()

    def settings(self) -> dict[str, str]:
        return metrics.settings()

    def set_setting(self, name: str, value: str) -> None:
        metrics.set_setting(name, value)

    def delete_setting(self, name: str) -> None:
        metrics.delete_setting(name)

    def owners(self) -> list[str]:
        return [name.strip() for name in get_settings().admin_users.split(",") if name.strip()]

    def add_note(self, actor: str, area: str, text: str) -> None:
        metrics.add_note(actor, area, text)

    def set_note_done(self, note_id: int, done: bool) -> bool:
        return metrics.set_note_done(note_id, done)

    def notes(self) -> list[tuple[int, float, str, str, bool, str]]:
        return metrics.notes()

    def audit(self, actor: str, action: str) -> None:
        metrics.audit(actor, action)

    def audits(self, limit: int) -> list[tuple[float, str, str]]:
        return metrics.audits(limit)
