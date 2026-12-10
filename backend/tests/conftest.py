import pytest

from core import metrics


@pytest.fixture(autouse=True)
def metrics_file(tmp_path):
    """사용 지표를 테스트마다 빈 임시 파일에 쓴다."""
    metrics.use(tmp_path / "metrics.sqlite3")
    yield
    metrics.use(None)
