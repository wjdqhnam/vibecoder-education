"""제한값. 기준은 docs/specs/api.md."""
from dataclasses import dataclass

MB = 1024 * 1024


@dataclass(frozen=True)
class Limits:
    upload_bytes: int = 30 * MB
    unzipped_bytes: int = 100 * MB
    compression_ratio: int = 100
    ratio_check_from: int = 1 * MB  # 아주 작은 압축 파일은 압축률로 거절하지 않는다
    total_files: int = 3000
    source_files: int = 500
    file_bytes: int = 1 * MB
    repository_bytes: int = 50 * MB
    download_bytes: int = 100 * MB
    job_seconds: float = 5 * 60
    running_jobs: int = 3
    queued_jobs: int = 10
    folder_seconds: float = 10 * 60
    result_seconds: float = 10 * 60
    # 아래는 명세에 숫자가 없어 정한 시작값이다
    analyses_per_client_hour: int = 5
    analyses_total_hour: int = 30
    llm_input_chars: int = 200_000
    llm_seconds: float = 150
    llm_parallel: int = 10
