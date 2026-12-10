"""분석 접수와 수집의 오류. 메시지는 사용자에게 그대로 보여 주는 문장이다."""


class AnalysisError(Exception):
    pass


class InvalidSource(AnalysisError):
    """주소 형식 오류, zip이 아님, 깨짐, 분석할 파일 없음."""


class LimitExceeded(AnalysisError):
    pass


class QueueFull(AnalysisError):
    pass


class RateLimited(AnalysisError):
    pass


class LlmFailed(AnalysisError):
    pass


class LoginRequired(AnalysisError):
    pass


class RepositoryNotFound(AnalysisError):
    pass


class UpstreamFailed(AnalysisError):
    pass


class JobNotFound(AnalysisError):
    pass
