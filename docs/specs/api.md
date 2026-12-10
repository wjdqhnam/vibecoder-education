# API 명세

프론트(Next.js)와 백엔드(FastAPI)가 주고받는 형식의 기준입니다. 실행 중인 서버의 `/docs`는 구현된 것만 보여 주며, 계획은 이 문서가 기준입니다.

## 공통

- 기본 주소: 프론트의 `NEXT_PUBLIC_API_BASE` (로컬 `http://localhost:8000`)
- JSON 필드 이름은 **camelCase**입니다. 백엔드 스키마는 `core/schema.py`의 `ApiModel`을 상속합니다(파이썬 코드에서는 snake_case).
- 오류 응답은 `{ "detail": "사용자에게 보여 줄 한국어 문장" }`입니다. 필수 필드 누락처럼 FastAPI가 만드는 422는 `detail`이 배열입니다.
- 로그인은 세션 쿠키로 합니다. 프론트는 모든 요청에 `credentials: "include"`를 넣습니다.
- 공개 저장소와 zip 분석은 로그인 없이 됩니다. 비공개 저장소는 GitHub 저장소 권한이 있는 로그인이 필요합니다.

## 목록

| 메서드와 경로 | 담당 | BC | 단계 | 상태 |
| --- | --- | --- | --- | --- |
| `GET /health` | 공통 | - | 1차 | 구현됨 |
| `POST /api/projects` | 백엔드 | `projects` | 1차 | 형식 검증만 구현 |
| `/api/auth/...`, `/api/me` | 백엔드 | `accounts` | 1차 | 예정 |
| `POST /api/analyses` | AI | `analysis` | 1차 | 예정 |
| `POST /api/analyses/upload` | AI | `analysis` | 1차 | 예정 |
| `GET /api/analyses/{id}` | AI | `analysis` | 1차 | 예정 |
| `DELETE /api/analyses/{id}` | AI | `analysis` | 1차 | 예정 |
| `POST /api/ask` | AI | `rag` | 1차 | 예정 |
| `POST /api/interview/evaluate` | AI | `interview` | 1차 | 예정 |
| `POST /api/bug-reports` | 백엔드 | `accounts` | 2차 | 초안 |
| `POST /api/events` | 공통 | `admin` | 1차 | 구현됨 (12/08) |
| `GET /api/admin/summary`, `GET /api/admin/audits` | 공통 | `admin` | 1차 | 구현됨 (12/08) |

## 흐름

    GitHub 주소: POST /api/projects → POST /api/analyses → GET /api/analyses/{id} 반복
    zip:         POST /api/analyses/upload → GET /api/analyses/{id} 반복
    PDF 보관과 복원: 서버를 부르지 않고 브라우저에서 처리

분석이 `done`이면 프론트가 결과를 브라우저에 저장합니다.

## 로그인 (FR-25~27, FR-22)

`{provider}`는 `github`, `google`, `kakao`입니다.

| 메서드와 경로 | 내용 |
| --- | --- |
| `GET /api/auth/{provider}/login` | 제공사 화면으로 이동. 로그인한 상태에서 `github`을 부르면 지금 계정에 GitHub을 연결 |
| `GET /api/auth/{provider}/callback` | 처음이면 가입(FR-26), 세션 쿠키를 심고 `FRONTEND_BASE_URL`로 이동. 실패하면 `?loginError=1`을 붙임 |
| `POST /api/auth/logout` | 204 |
| `GET /api/me` | 200 `Me`, 로그인하지 않았으면 401 |
| `DELETE /api/me` | 탈퇴, 계정 정보 삭제, 204 (FR-27) |

```ts
type Me = {
  id: string;
  name: string;
  provider: "github" | "google" | "kakao";
  /** 비공개 저장소를 읽을 수 있는 GitHub 연결이 있는지 */
  githubRepoAccess: boolean;
  /** 관리자 페이지를 볼 수 있는지. 서버의 `ADMIN_USERS`에 `id`가 있으면 true */
  admin: boolean;
};
```

백엔드와 AI의 접점은 `backend/core/auth.py` 하나입니다.

```python
@dataclass(frozen=True)
class CurrentUser:
    id: str
    github_token: str | None   # 비공개 저장소를 읽을 때만 사용

def get_current_user() -> CurrentUser | None   # FastAPI 의존성, 로그인 전이면 None
```

지금은 항상 `None`을 돌려줍니다. 백엔드 담당이 세션 쿠키를 읽도록 구현하며, 이름과 형식은 유지합니다. 토큰은 응답, 로그, 분석 결과, PDF에 넣지 않습니다.

## POST /api/projects (FR-01, FR-02, FR-22)

요청 `{ "sourceUrl": "https://github.com/owner/repo" }`

성공 201 `{ "id": "문자열", "sourceUrl": "https://github.com/owner/repo", "private": false }` (`private`는 예정)

| 상태 | 경우 |
| --- | --- |
| 422 | GitHub 저장소 주소 형식이 아님 |
| 401 | 저장소를 찾을 수 없고 로그인하지 않음 (비공개라면 로그인 필요) |
| 404 | 로그인했지만 저장소가 없거나 권한이 없음 |
| 502 | GitHub 확인에 실패 |

`sourceUrl`은 `https://`로 시작해야 합니다. 화면에서 `github.com/...`만 입력하면 프론트가 `https://`를 붙입니다.

## POST /api/analyses (FR-03, FR-08, FR-22)

요청 `{ "sourceUrl": "https://github.com/owner/repo" }`

성공 202 `AnalysisJob`

| 상태 | 경우 |
| --- | --- |
| 422 | 주소 형식 오류 |
| 401 / 404 | `POST /api/projects`와 같음 |
| 413 | 저장소가 크기 한도를 넘음 |
| 429 | 요청 한도 초과 또는 대기열이 가득 참 |
| 502 | GitHub 확인에 실패 |

## POST /api/analyses/upload (FR-01)

`multipart/form-data`, 필드 이름 `file`(zip). 성공 202 `AnalysisJob`

| 상태 | 경우 |
| --- | --- |
| 422 | zip이 아니거나, 깨졌거나, 분석할 파일이 없음 |
| 413 | 크기, 파일 수 또는 압축률 한도 초과 |
| 429 | 요청 한도 초과 또는 대기열이 가득 참 |

## 제한값

시작값이며 샘플 저장소로 확인해 조정합니다. 파일 관련 값은 `node_modules`, `.git`, `dist`, `build`를 제외한 뒤의 기준입니다.

| 항목 | 값 |
| --- | --- |
| zip 업로드 크기 | 30MB |
| 압축을 푼 총 크기 | 100MB |
| 압축률 | 100배를 넘으면 거절 |
| 전체 파일 수 | 3,000개 |
| 분석 대상 소스 파일 수 | 500개 |
| 파일 하나 | 1MB를 넘으면 분석에서 제외 |
| GitHub 저장소 크기 | 약 50MB (내려받기 전에 API로 확인) |
| 분석 시간 | 5분 |
| 동시 분석 | 3개 |
| 대기열 | 10개 |

한도를 넘으면 `detail`에 이유와 해결 방법을 함께 적습니다. 예: "node_modules를 빼고 다시 압축해 주세요".

## GET /api/analyses/{id}

성공 200 `AnalysisJob`. 404는 서버가 모르는 id입니다(재시작 등). 프론트는 분석을 다시 요청하도록 안내합니다. 비공개 저장소의 작업은 요청한 본인에게만 보여 주고, 다른 사람에게는 404를 돌려줍니다(NFR-06).

서버는 내려받은 코드와 작업 폴더를 분석이 끝나는 즉시 삭제합니다. 결과는 프론트가 받아 갈 수 있도록 메모리에만 최대 10분 두었다가 버립니다.

```ts
type AnalysisJob = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  /** queued일 때 대기 순번(1부터), 그 밖에는 null */
  queuePosition: number | null;
  /** 0 파일 구조 읽는 중, 1 큰 영역으로 나누는 중, 2 영역 사이의 연결 찾는 중, 3 면접 질문 만드는 중 */
  step: 0 | 1 | 2 | 3;
  /** failed일 때만 */
  error: string | null;
  /** done일 때만 */
  result: Analysis | null;
};

type Analysis = {
  id: string;
  createdAt: string;                   // ISO 8601
  source: {
    type: "github" | "zip";
    name: string;                      // 저장소 이름 또는 zip 파일 이름
    url: string | null;                // zip이면 null
    private: boolean;                  // zip은 true
  };
  map: MapNode;
  interview: InterviewItem[];
};
```

## DELETE /api/analyses/{id} (FR-23)

분석을 취소합니다. 대기 중이거나 실행 중인 작업을 멈추고, 서버의 작업 폴더와 결과를 지웁니다. 끝난 작업의 결과를 지울 때도 씁니다.

성공 204. 서버가 모르는 id는 404이며, 취소한 뒤의 `GET`도 404입니다.

## 지도 형식: MapNode

원본은 [`frontend/lib/types.ts`](../../frontend/lib/types.ts)입니다. 예시는 `frontend/lib/data.ts`의 "모여봐"입니다.

```ts
type Evidence = { path: string; startLine: number; endLine: number };

type MapNode = {
  id: string;
  name: string;
  tech: string;
  summary: string;
  pitch: string;                       // 면접에서 그대로 말할 수 있는 설명
  why?: { choice: string; alternative: string; limit: string };
  pos: { x: number; y: number };       // 부모 지도 위의 위치 0~100
  children?: MapNode[];
  edges?: { from: string; to: string; label: string;
            guessed?: boolean }[];             // 코드에서 직접 호출을 확인하지 못한 연결
  flow?: boolean;                      // 하위 노드가 데이터가 거치는 단계인 기능
  segments?: { from: string; to: string; steps: string[];  // 기능에만. 데이터가 출발해 도착할 때까지
               failure: boolean }[];             // 실패했을 때만 지나는 길
  io?: { receives: string; passes: string; branches: string[] };  // 단계에만
  architecture?: {                     // 최상위 노드에만. layer 1 화면, 2 서버, 3 저장소와 외부 서비스
    parts: { id: string; layer: number; name: string; tech: string; summary: string }[];
    links: { from: string; to: string; label: string }[];
  };
  code?: { path: string; startLine: number; source: string;
           notes: { from: number; to: number; title: string; body: string }[] };
  questions: { id: string; q: string; weak: string; strong: string; followUp?: string;
               evidence?: Evidence[]; inferred?: boolean }[];
  evidence?: Evidence[];               // summary, pitch, why의 근거 (FR-09)
  inferred?: boolean;                  // 근거 없이 추정한 설명이면 true (NFR-05)
};
```

화면이 깨지지 않으려면 분석 결과가 지켜야 하는 조건입니다.

1. 맨 위 노드의 `id`는 `root`이고, 그 `pitch`가 요약 화면의 1분 소개입니다.
2. 깊이는 세 단계까지입니다: 전체 구조(root) → 기능(`flow: true`) → 단계. 기능의 `segments.steps`가 `children`의 id를 순서대로 담고, 실패 길은 성공 길 뒤에 둡니다. `edges`는 이어지는 두 단계 사이에만 있습니다.
3. 노드 `id`는 영문 소문자, 숫자, `-`만 쓰고 형제끼리 겹치지 않습니다. 질문 `id`는 지도 전체에서 겹치지 않습니다.
4. 기능은 1~5개, 기능의 단계는 1~18개입니다. 맨 아래 노드(단계)는 `code`와 `io`를 가집니다. 같은 코드가 여러 단계에 나올 수 있습니다. root와 기능의 `pitch`는 줄바꿈이 있는 말하기용 설명이며 파일명과 함수명을 쓰지 않습니다.
5. `code.notes`는 1개 이상이고, 줄 번호는 `source` 범위 안이며 서로 겹치지 않습니다.
6. 전체 질문은 15개이며(FR-10), root와 기능에만 둡니다. root와 모든 기능에 1개 이상 있고, 단계의 `questions`는 빈 배열입니다.
7. `edges`의 `from`, `to`는 같은 노드의 자식 `id`입니다.
8. `pos`는 블록이 겹치지 않게 15~85 사이에 둡니다.
9. `evidence`가 없는 설명은 `inferred: true`입니다. 근거의 파일과 줄은 실제 저장소에 있어야 합니다.

## 면접 형식: InterviewItem (FR-17, FR-18)

```ts
type InterviewItem = {
  questionId: string;                  // 지도 안의 질문 id
  path: string[];                      // 그 질문이 있는 노드까지의 id (root 제외)
  points: {
    label: string;                     // 짚어야 하는 핵심
    why: string;                       // 왜 필요한지
    follow: string;                    // 빠졌을 때의 꼬리 질문
    keywords: string[];                // 소문자, 공백 없음. 하나라도 답변에 있으면 짚음
  }[];
};
```

항목은 6개, 항목마다 `points`는 2~3개입니다. 실제 분석 결과의 판정은 [`POST /api/interview/evaluate`](#post-apiinterviewevaluate-fr-19)가 합니다. `keywords`는 예시 프로젝트와, 판정 요청이 실패했을 때 프론트가 쓰는 대체 판정용입니다(답변에서 공백을 없애고 소문자로 바꾼 뒤 포함 여부).

## POST /api/ask (FR-14, FR-16, NFR-05)

서버가 코드를 보관하지 않으므로 프론트가 질문과 함께 관련 코드를 보냅니다.

```ts
type AskRequest = {
  question: string;
  path: string[];                      // 지금 보는 노드
  note: { from: number; to: number; title: string; body: string } | null;  // 선택한 줄 해설
  sources: { path: string; startLine: number; source: string }[];
  allowGuess: boolean;                 // 처음에는 false
  candidates: { questionId: string; q: string }[];  // 지도에 준비된 질문. 없으면 []
};

type AskResponse = {
  status: "matched" | "answered" | "guess" | "noEvidence";
  answer: Answer | null;               // matched와 noEvidence면 null
  matchedQuestionId: string | null;    // matched일 때만
};
```

`Answer`는 [`frontend/lib/answers.ts`](../../frontend/lib/answers.ts)의 형식이며, 각 `step`에 `evidence?: Evidence[]`를 더합니다.

`matched`는 `candidates` 중 뜻이 같은 질문을 찾은 경우로, 화면은 그 질문의 준비된 답변을 보여 줍니다. 서버가 임베딩을 쓰지 않으면 `matched`는 나오지 않습니다([ai.md](ai.md)의 A8).

각 `step`의 `path`는 요청의 `path` 그대로입니다. `lines`는 근거가 `sources`의 첫 번째 코드(지금 보는 코드)에 있을 때만 주고, 다른 코드의 근거는 `evidence`에만 담습니다.

근거를 못 찾으면 `noEvidence`를 돌려줍니다. 화면은 "답할 수 없다"고 알리고, 사용자가 원하면 `allowGuess: true`로 다시 보내 `guess`를 받아 "추정"으로 표시합니다.

## POST /api/interview/evaluate (FR-19)

```ts
type EvaluateRequest = {
  question: string;
  points: { label: string; why: string }[];
  answer: string;
  sources: { path: string; startLine: number; source: string }[];
};

type EvaluateResponse = {
  results: {                           // points와 같은 순서
    verdict: "used" | "mentioned" | "notUsed";
    hit: boolean;                      // verdict가 used일 때만 true
    quote: string | null;              // 판정의 근거가 된 답변 속 문장. 답변에 없으면 null
    reason: string;
    evidence: Evidence[];
  }[];
  followUp: string | null;
};
```

- `used`는 그 핵심을 실제로 했거나 설명함, `mentioned`는 단어만 언급함, `notUsed`는 안 했다고 말했거나 다루지 않음입니다.
- `quote`는 서버 코드가 답변에 실제로 있는지 확인합니다. 확인되지 않으면 `hit`는 false입니다.
- 서버는 답변을 저장하거나 로그에 남기지 않습니다.
- 요청 한도를 넘으면 429, LLM 호출에 실패하면 502입니다. 프론트는 오류이거나 15초 안에 응답이 없으면 `keywords` 판정으로 이어 갑니다.

## PDF 내보내기와 불러오기 (FR-29): 브라우저에서 처리

서버 API가 없습니다. PDF에 담는 형식은 다음과 같고, `Analysis`를 바꾸면 이 형식에 영향이 있습니다.

```ts
type ProjectArchive = {
  version: 1;
  analysis: Analysis;
  known: string[];                     // 준비됨으로 표시한 질문 id
};
```

- 본문: 1분 소개, 영역과 기능의 설명, 선택·대안·한계, 질문 15개와 두 답변, 준비 상태. 한글 글꼴을 PDF에 포함합니다.
- 첨부 파일 `project.json`: `ProjectArchive` 전체(UTF-8). 화면 복원은 이 첨부만 사용합니다.
- 불러올 때: 20MB를 넘는 파일은 거절합니다. PDF는 믿을 수 없는 입력이므로 `project.json`의 형식과 지도 조건을 검사하고, 내용은 글자로만 화면에 보여 줍니다. 모르는 `version`은 안내하고 열지 않습니다.

## 버그 제보 (FR-28, 2차 초안)

`POST /api/bug-reports`. 단계가 오면 백엔드 담당이 상세화합니다.

## 사용 지표와 관리자 페이지 (2026-12-08 추가)

설계는 "수집 데이터, 동의, 관리자 페이지 정리"(12/06)를 따릅니다. 기본으로는 숫자만 모읍니다. 계정, 저장소 이름과 경로, 코드, 질문과 답변 원문, IP는 저장하지 않습니다. 저장하는 값은 숫자, 참/거짓, 40자 이하의 코드 문자열뿐이고 그 밖의 값은 서버가 버립니다. 원시 이벤트는 90일 뒤 날짜별 개수만 남기고 지우고, 관리자 기록은 1년 뒤 지웁니다. 저장 위치는 서버의 SQLite 파일(`METRICS_DB`, 기본 `backend/data/metrics.sqlite3`)입니다.

서버가 직접 남기는 것:

| 종류 | 값 |
| --- | --- |
| `analysis` | 성공·실패·취소, 멈춘 단계, 실패 이유 코드, 걸린 시간, 대기 시간, 파일 수 구간, 크기 구간, 기능·질문 수, 근거가 확인된 단계 수 |
| `repo_lang`, `repo_ext_other`, `repo_tag` | 언어별 파일 수와 비율, 전용 파서가 없는 확장자(상위 20개), 지도에 적힌 기술 이름 |
| `llm` | 기능 이름, effort, 토큰, 시간, 재시도 여부, 응답 상태 |
| `evaluate`, `ask` | 판정 수와 짚은 수·인용 일치 수, 답변 결과와 질문 주제(`concept`, `location`, `flow`, `interview`, `other`), 시간 |
| `login`, `limit`, `queue` | 로그인 성공·실패, 한도 초과 종류, 대기열 길이 |

### POST /api/events

화면이 보내는 이벤트입니다. 로그인 없이 보낼 수 있고 응답은 204입니다. 모르는 `kind`나 범위를 벗어난 값은 422, 한 클라이언트가 1분에 120번을 넘기면 429입니다.

```ts
type EventRequest =
  | { kind: "tour_start" | "example_open" | "pdf_export" | "result_load"; props?: {} }
  | { kind: "visit"; props: { returning: boolean } }
  | { kind: "tour_step"; props: { step: number } }
  | { kind: "tour_end"; props: { step: number; finished: boolean } }
  | { kind: "interview_done"; props: { items: number; hit: number; total: number } }
  | { kind: "interview_item"; props: { slot: number; points: number; hit: number; first: number; dontknow: boolean; fallback: boolean; follow: boolean } }
  | { kind: "feedback"; props: { target: "ask" | "evaluate"; up: boolean; reason?: "wrong" | "vague" | "hard" | "slow" | "other" } };
```

### 선택 동의: GET·PUT /api/me/consent

```ts
type Consent = { keepText: boolean; training: boolean };  // 기본은 둘 다 false
```

- 로그인해야 합니다(401). `training`은 `keepText`가 true일 때만 켜집니다.
- `keepText`를 끄면 그 사용자의 보관된 질문과 답변을 바로 지웁니다. `DELETE /api/me`(탈퇴)도 모두 지웁니다.
- 보관은 `POST /api/ask`와 `POST /api/interview/evaluate`의 요청에 `store: true`가 있고, 로그인했고, `keepText`에 동의했을 때만 합니다. 화면은 공개 저장소를 분석할 때 사용자가 그 프로젝트의 보관을 고른 경우에만 `store: true`를 보냅니다(zip과 비공개 저장소는 보내지 않음).
- 보관한 내용은 철회하지 않아도 1년 뒤 지웁니다.
- 보관하는 것: 질문, 답변, 판정 결과와 인용문. 코드, 경로, 저장소 이름은 보관하지 않습니다. 소유자는 사용자 id의 해시로만 적습니다.

### 관리자 API

관리자만 씁니다. 로그인하지 않았으면 401, 관리자가 아니면 403, 로그인한 지 12시간이 넘었으면 401입니다. 관리자는 환경 변수 `ADMIN_USERS`와 설정의 `admins`에 적힌 사용자입니다. 설정은 `ADMIN_USERS`에 적힌 관리자만 바꿉니다(그 밖은 403). 조회, 설정 변경, 기록 추가, 내보내기는 모두 감사 로그에 남습니다.

| 경로 | 내용 |
| --- | --- |
| `GET /api/admin/summary?days=7\|30\|90` | 기간의 집계와 직전 같은 기간의 개요, 경고 문장. 형식은 `frontend/lib/types.ts`의 `AdminSummary`. 표본이 5건보다 적은 세부 항목은 "5건 미만 합계"로 합쳐집니다 |
| `GET /api/admin/settings`, `PUT /api/admin/settings` | `{ values, canEdit, needsApproval, pending: { name, value, actor }[] }`. `ADMIN_USERS`에 관리자가 둘 이상이면 `PUT`은 변경을 `pending`에 올리기만 하고, 올린 사람이 아닌 관리자가 `POST /api/admin/settings/{name}/approve`를 불러야 반영됩니다(자기 것을 승인하거나 기다리는 변경이 없으면 409). `DELETE /api/admin/settings/{name}/pending`은 올린 변경을 버립니다. 관리자가 한 명이면 바로 반영됩니다. `PUT`의 본문은 `{ name, value }`. 바꿀 수 있는 값: `running_jobs`, `queued_jobs`, `analyses_per_client_hour`, `analyses_total_hour`, `daily_cost_limit`(달러, 넘으면 LLM 호출을 멈춤), `admins` |
| `GET·POST /api/admin/notes`, `PATCH /api/admin/notes/{id}` | 관리자가 남기는 기록(제한값 조정 제안, 파서 추가 대상 등). 영역은 `limits`, `parser`, `effort`, `quality`, `interview`, `ask` |
| `GET /api/admin/audits` | 최근 100건의 `{ at, actor, action }` |
| `GET /api/admin/export.csv?days=` | 날짜와 종류별 개수 |
