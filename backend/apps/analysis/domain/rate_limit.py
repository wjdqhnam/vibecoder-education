"""분석 요청 횟수 제한. LLM 비용이 새지 않게 최근 한 시간의 접수 수를 센다."""
from collections import deque

from apps.analysis.domain.errors import RateLimited

HOUR = 3600.0


class RateLimit:
    def __init__(self, per_client: int, total: int) -> None:
        self._per_client = per_client
        self._total = total
        self._accepted: deque[tuple[float, str]] = deque()

    def resize(self, per_client: int, total: int) -> None:
        self._per_client, self._total = per_client, total

    def check(self, client: str, now: float) -> None:
        while self._accepted and now - self._accepted[0][0] >= HOUR:
            self._accepted.popleft()
        if sum(1 for _, who in self._accepted if who == client) >= self._per_client:
            raise RateLimited(f"분석은 한 시간에 {self._per_client}번까지 할 수 있습니다. 잠시 후 다시 시도해 주세요.")
        if len(self._accepted) >= self._total:
            raise RateLimited("지금은 분석 요청이 많습니다. 잠시 후 다시 시도해 주세요.")

    def record(self, client: str, now: float) -> None:
        self._accepted.append((now, client))
