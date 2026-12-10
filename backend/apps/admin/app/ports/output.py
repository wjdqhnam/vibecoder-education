from abc import ABC, abstractmethod
from typing import Any


class MetricsStore(ABC):
    @abstractmethod
    def record(self, kind: str, props: dict[str, Any]) -> None: ...

    @abstractmethod
    def events(self, days: int, skip: int = 0) -> list[tuple[str, str, dict[str, Any]]]:
        """최근 days일의 (날짜, 종류, 값). skip을 주면 그만큼 앞선 기간이다."""

    @abstractmethod
    def daily_counts(self, days: int) -> list[tuple[str, str, int]]:
        """(날짜, 종류, 개수)."""

    @abstractmethod
    def prices(self) -> tuple[float, float]:
        """100만 토큰당 (입력, 출력) 달러."""

    @abstractmethod
    def cost_today(self) -> float: ...

    @abstractmethod
    def consents(self) -> dict[str, int]:
        """선택 동의를 한 사람 수와 보관 중인 원문 수."""

    @abstractmethod
    def settings(self) -> dict[str, str]: ...

    @abstractmethod
    def set_setting(self, name: str, value: str) -> None: ...

    @abstractmethod
    def delete_setting(self, name: str) -> None: ...

    @abstractmethod
    def owners(self) -> list[str]:
        """설정을 바꿀 수 있는, 서버에 등록된 관리자."""

    @abstractmethod
    def add_note(self, actor: str, area: str, text: str) -> None: ...

    @abstractmethod
    def set_note_done(self, note_id: int, done: bool) -> bool: ...

    @abstractmethod
    def notes(self) -> list[tuple[int, float, str, str, bool, str]]:
        """(번호, 시각, 영역, 내용, 끝냄, 적은 사람)."""

    @abstractmethod
    def audit(self, actor: str, action: str) -> None: ...

    @abstractmethod
    def audits(self, limit: int) -> list[tuple[float, str, str]]:
        """최근 것부터 (시각, 관리자, 한 일)."""
