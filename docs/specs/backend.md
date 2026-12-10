# 기능 명세: 백엔드 (`cloverky`)

먼저 읽기: [README.md](README.md), [api.md](api.md), [`backend/CLAUDE.md`](../../backend/CLAUDE.md). 담당 폴더는 `backend/apps/projects`, `backend/apps/accounts`, 작업 브랜치는 `feat/backend`입니다. 로그인 접점인 `backend/core/auth.py`의 구현도 맡습니다.

## 목표

저장소 확인과 로그인 API를 만듭니다. 분석·면접·검색은 AI 담당이고, PDF는 프론트가 브라우저에서 처리합니다.

## 지금 상태

`POST /api/projects`가 주소 형식만 검사하고 메모리에 저장합니다. `accounts`에 GitHub 로그인이 있고(2026-12-08, AI 담당이 추가), `core/auth.py`가 세션 쿠키를 읽습니다. 세션과 토큰은 서버 메모리에만 있어 서버를 다시 시작하면 로그아웃됩니다. DB, Google·카카오는 아직 없습니다.

## 1차 작업 (순서대로)

- [ ] **B1. 저장소 확인** (FR-01, FR-02): GitHub API로 저장소의 존재, 접근 가능 여부, 크기를 확인합니다. `.git`이나 끝의 `/`가 붙은 주소도 정리합니다.
  - `app/ports/output.py`에 추상 클래스, `adapter/outbound`에 GitHub 구현을 둡니다. 라이브러리는 `requirements.txt`에 추가합니다.
  - 완료: [api.md](api.md)의 401·404·422·502가 한국어 `detail`로 나옵니다. 테스트는 가짜 구현으로 네트워크 없이 통과합니다.
- [ ] **B2. DB와 GitHub 로그인** (FR-25, FR-26): 사용자 저장, 세션 쿠키(`HttpOnly`, `Secure`), `GET /api/me`, 로그아웃, `core/auth.py` 구현. OAuth `state`를 검사합니다.
  - 된 것(12/08): GitHub 로그인, 세션 쿠키, `GET`·`DELETE /api/me`, 로그아웃, `state` 검사. 콜백 주소는 `BACKEND_BASE_URL`로 만듭니다. 남은 것: DB 저장(지금은 메모리), 실제 GitHub으로 확인.
  - 완료: 처음 로그인하면 가입되고, `get_current_user`가 AI 코드에서 동작합니다.
- [ ] **B3. 비공개 저장소 권한** (FR-22, NFR-06): GitHub 저장소 읽기 권한을 받습니다. 사용자가 고른 저장소만 읽기 전용으로 허용할 수 있는 GitHub App을 우선 검토합니다.
  - 된 것(12/08): OAuth App의 `repo` 권한으로 받습니다. 이 권한은 읽기만 따로 받을 수 없어 쓰기까지 포함합니다. 토큰은 서버 메모리에만 두고 응답과 로그에 넣지 않습니다. 남은 것: GitHub App으로 바꿔 읽기 전용·저장소 선택으로 좁히기, 토큰 암호화 보관.
  - 토큰은 암호화해 보관하고 응답과 로그에 남기지 않습니다. 다른 사용자의 권한으로는 접근할 수 없습니다.
- [ ] **B4. Google·카카오 로그인** (FR-25)
- [ ] **B5. 탈퇴** (FR-27): 계정 정보와 저장한 토큰을 삭제합니다.
- [ ] **B6. 사용자별 요청 제한**: 분석 요청의 횟수와 간격을 제한합니다. 위치(공통 미들웨어 등)는 AI 담당과 정합니다.

## 2차

버그 제보(FR-28), 사용량 관리(FR-24, NFR-07)

## 사용 지표와 관리자 (12/08, AI 담당이 추가)

`backend/core/metrics.py`가 숫자만 SQLite 파일에 남기고, `apps/admin`이 화면 이벤트 접수와 관리자용 집계를 맡습니다. 형식은 [api.md](api.md#사용-지표와-관리자-페이지-2026-12-08-추가). 관리자는 환경 변수 `ADMIN_USERS`(쉼표로 구분한 사용자 `id`)로 정합니다. 선택 동의와 원문 보관은 `core/consent.py`, 관리자가 바꾸는 한도와 하루 비용 상한은 같은 파일의 설정 표에 있습니다. 남은 것: 학습용 데이터의 개인정보 제거와 내보내기(학습 방식이 정해진 뒤), DB로 옮기기. 설정 변경은 등록된 관리자가 둘 이상이면 다른 관리자의 승인을 받아야 반영됩니다.

## 다른 담당과의 접점

- 프론트: [api.md](api.md)의 형식을 지킵니다. 스키마는 `core/schema.py`의 `ApiModel`을 상속합니다.
- AI: `apps/analysis`를 import하지 않습니다. 로그인 정보는 `core/auth.py`로만 넘깁니다.
- 인프라: OAuth 콜백 주소, DB, 비밀값을 12/07에 함께 정합니다. 새 환경 변수는 `core/config.py`와 `backend/.env.example`에 추가합니다.

## 확인 방법

    cd backend
    .venv\Scripts\python -m pytest -q

`uvicorn main:app --reload` 후 http://localhost:8000/docs 에서 요청해 봅니다.