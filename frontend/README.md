# 바이브온 (VibeOn) 프론트

바이브코딩으로 만든 프로젝트를 구조 지도, 코드 해설, 모의 면접으로 설명할 수 있게 돕는 웹의 **프론트엔드**입니다.
서버(clone, 분석, LLM, 대기열, 삭제)는 백엔드·AI·인프라 담당이 만들고, 이 저장소는 화면만 다룹니다.

## 실행

Node.js 20 이상이 필요합니다.

    npm install
    npm run dev

http://localhost:3000 을 엽니다. 음성 기능은 Chrome, Edge에서 마이크 권한을 허용해야 동작합니다.

## 폴더 구조

```
app/                    Next.js 진입점
  layout.tsx            글꼴, 페이지 제목
  page.tsx              App과 튜토리얼을 띄움
  globals.css           전체 스타일 (화면별 주석으로 구역 나눔)
components/
  App.tsx               공통 헤더와 해시 라우팅 (#/map, #/erd, #/flow, #/summary, #/interview, #/login)
  start/                시작 화면(입력, 대기열, 진행, 오류)
  account/              로그인·회원가입, 사용자 메뉴·탈퇴 확인
  report/               버그 알리기 창
  map/                  구조 지도(자동 배치 포함), ERD, 흐름도, 코드 줄 해설, 면접 질문 목록
  assistant/            말로 물어보기 도우미와 답변 그림
  interview/            면접관 모드
  summary/              면접 전 요약
  tour/                 첫 방문 튜토리얼
lib/
  types.ts              화면이 쓰는 데이터 형태 (MapNode 등)
  speech.ts             브라우저 음성 인식·합성
  mock/                 서버가 생기면 API로 바뀔 예시 데이터와 임시 로직
    data.ts             예시 프로젝트 "모여봐"의 지도·해설·질문
    answers.ts          도우미 답변 (지금은 핵심 단어 매칭)
    interview.ts        면접 판정 (지금은 핵심 단어 판정)
    diagrams.ts         ERD와 핵심 흐름 예시
docs/                   기획 문서와 디자인 시안 (로컬 전용, 저장소에 올리지 않음)
```

## 화면 주소

| 주소 | 화면 |
|---|---|
| `/` | 시작 (GitHub 주소, zip·폴더, 외부 LLM 동의) |
| `/#/login` | 로그인 |
| `/#/map` | 구조 지도, 블록을 누르면 `/#/map/영역/기능`으로 내려감 |
| `/#/erd` | ERD (구조 지도 위의 탭) |
| `/#/flow` | 핵심 실행 흐름 (구조 지도 위의 탭) |
| `/#/summary` | 면접 전 요약 |
| `/#/interview` | 면접관 모드 |

## 백엔드와 붙일 곳

서버가 없어서 아래는 가짜 값으로 화면만 동작합니다. 코드에서 `shortcut:` 주석으로 찾을 수 있습니다.

| 위치 | 지금 | 붙일 것 |
|---|---|---|
| `components/start/Start.tsx` 대기 순번 | 2번째부터 줄어드는 가짜 값 | 작업 상태 API의 대기 순번 |
| `components/start/Start.tsx` 오류 | 주소에 `python`이 있으면 미지원 언어 오류 | 서버가 주는 오류 (JS/TS 아님, 너무 큼, 시간 초과 등) |
| `components/start/Start.tsx` 폴더 업로드 | 크기·파일 수 확인까지만 | 브라우저에서 zip으로 묶어 업로드 |
| `components/account/Login.tsx` | 어떤 버튼이든 첫 로그인으로 보고 가입 화면을 띄움, 로그인 상태는 메모리에만 | OAuth (처리 위치는 미정) |
| `components/account/UserMenu.tsx` 탈퇴 | 확인 후 로그아웃만 | 서버 탈퇴 API |
| `components/report/BugReport.tsx` | 접수 화면만, 실제 전송 없음 | 받을 곳 (백엔드 저장, 이메일, GitHub Issues 중 미정) |
| `lib/mock/diagrams.ts` | 예시 ERD·흐름 고정 | 분석 결과의 ERD·흐름 데이터 (`lib/types.ts`의 `Erd`, `Flow`) |
| `lib/mock/*` | 예시 프로젝트 "모여봐" 고정 | 분석 결과 JSON. `lib/types.ts`의 `MapNode` 형태면 화면을 그대로 씀 |

## 지켜야 할 규칙 (팀 결정)

- 분석 결과와 코드 스니펫은 **브라우저 메모리에만** 둡니다. localStorage·IndexedDB에 저장하지 않습니다. 단, 면접 준비 체크(`vibe-known`)는 localStorage에 있으며 허용 여부는 미결입니다.
- PDF는 서버가 아니라 브라우저에서 만듭니다 (헤더의 "PDF로 저장", `window.print()` + 인쇄용 CSS).
- 지원 언어는 MVP 기준 JS/TS입니다.
- 이 프로젝트의 Next.js는 16 버전이라 예전 문서와 다를 수 있습니다. 코드를 쓰기 전에 `node_modules/next/dist/docs/`를 확인하세요 (`AGENTS.md` 참고).
