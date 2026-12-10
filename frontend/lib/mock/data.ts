import type { MapNode } from "../types";

const lines = (...l: string[]) => l.join("\n");

/* ───────────── 화면 ───────────── */

const feed: MapNode = {
  id: "feed",
  name: "모임 목록",
  tech: "서버 컴포넌트",
  summary: "모집 중인 모임을 최신순으로 보여주는 첫 화면입니다.",
  pitch:
    "목록은 서버 컴포넌트에서 DB를 바로 조회해 렌더링합니다. 첫 화면이 빠르게 보이고, 조회 코드가 브라우저 번들에 포함되지 않습니다.",
  pos: { x: 25, y: 50 },
  code: {
    path: "app/page.tsx",
    startLine: 1,
    source: lines(
      "import { prisma } from '@/lib/prisma';",
      "import { GroupCard } from '@/components/GroupCard';",
      "",
      "export const revalidate = 60;",
      "",
      "export default async function Home() {",
      "  const groups = await prisma.group.findMany({",
      "    where: { status: 'OPEN' },",
      "    orderBy: { createdAt: 'desc' },",
      "    include: { _count: { select: { members: true } } },",
      "    take: 20,",
      "  });",
      "",
      "  return groups.map((g) => <GroupCard key={g.id} group={g} />);",
      "}"
    ),
    notes: [
      { from: 4, to: 4, title: "60초 캐시", body: "한 번 만든 페이지를 60초 동안 재사용합니다. 그 사이 새 모임은 바로 보이지 않을 수 있습니다." },
      { from: 6, to: 9, title: "서버에서 직접 조회", body: "API를 거치지 않고 서버에서 DB를 읽습니다. 이 함수는 브라우저에서 실행되지 않습니다." },
      { from: 10, to: 10, title: "N+1 방지", body: "모임마다 인원수를 따로 조회하면 쿼리가 21번 나갑니다. _count로 한 번에 가져옵니다." },
      { from: 11, to: 11, title: "20개 제한", body: "페이지네이션은 아직 없습니다. 21번째 모임부터는 볼 방법이 없다는 한계가 있습니다." },
    ],
  },
  questions: [
    {
      id: "feed-2",
      q: "N+1 문제가 무엇이고, 이 화면에서는 어떻게 피했나요?",
      weak: "Prisma가 알아서 최적화해 줍니다.",
      strong: "목록 1번 + 항목마다 1번씩 추가 쿼리가 나가는 문제입니다. include의 _count를 써서 인원수를 목록 조회와 함께 가져왔습니다. 반복문 안에서 count를 호출했다면 N+1이 됐을 겁니다.",
    },
  ],
};

const joinButton: MapNode = {
  id: "join-button",
  name: "참여 버튼",
  tech: "클라이언트 컴포넌트",
  summary: "참여 요청을 보내고 결과에 따라 화면을 갱신합니다.",
  pitch:
    "버튼만 클라이언트 컴포넌트로 분리했습니다. 요청 중에는 버튼을 비활성화하고, 성공하면 서버 데이터를 다시 불러옵니다.",
  pos: { x: 75, y: 50 },
  code: {
    path: "components/JoinButton.tsx",
    startLine: 1,
    source: lines(
      "'use client';",
      "",
      "export function JoinButton({ groupId }: { groupId: string }) {",
      "  const router = useRouter();",
      "  const [pending, setPending] = useState(false);",
      "",
      "  async function join() {",
      "    setPending(true);",
      "    const res = await fetch('/api/groups/' + groupId + '/join', {",
      "      method: 'POST',",
      "    });",
      "    setPending(false);",
      "    if (res.ok) router.refresh();",
      "    else alert((await res.json()).message);",
      "  }",
      "",
      "  return <button disabled={pending} onClick={join}>참여하기</button>;",
      "}"
    ),
    notes: [
      { from: 1, to: 1, title: "클라이언트 경계", body: "클릭 이벤트와 상태가 필요해서 이 컴포넌트만 브라우저에서 실행합니다." },
      { from: 17, to: 17, title: "중복 클릭 방지", body: "요청 중에는 버튼이 잠깁니다. 다만 UX 보호일 뿐이고, 서버에서도 중복을 막아야 합니다." },
      { from: 8, to: 12, title: "예외 처리 빈틈", body: "네트워크 오류로 fetch가 실패하면 pending이 true로 남습니다. try/finally가 필요합니다." },
      { from: 13, to: 13, title: "서버 데이터 갱신", body: "전체 새로고침 없이 서버 컴포넌트를 다시 렌더링합니다." },
    ],
  },
  questions: [
    {
      id: "join-button-1",
      q: "버튼을 비활성화했으니 중복 참여는 막힌 건가요?",
      weak: "네, 두 번 못 누르니까 괜찮아요.",
      strong: "아니요. 여러 탭이나 직접 API 호출은 막지 못합니다. 실제 방어는 DB의 (userId, groupId) 유니크 제약이 하고, 버튼 비활성화는 사용자 경험을 위한 것입니다.",
    },
    {
      id: "join-button-2",
      q: "이 코드에서 개선해야 할 부분이 있다면요?",
      weak: "딱히 없고 잘 동작합니다.",
      strong: "fetch가 예외를 던지면 pending이 풀리지 않아 버튼이 계속 잠깁니다. try/finally로 감싸고, alert 대신 버튼 아래에 오류를 표시하겠습니다.",
    },
  ],
};

/* ───────────── API ───────────── */

const joinApi: MapNode = {
  id: "join",
  name: "모임 참여",
  tech: "POST /api/groups/:id/join",
  summary: "로그인과 정원을 확인한 뒤 참여자를 저장합니다.",
  pitch:
    "정원 확인과 저장을 하나의 트랜잭션으로 묶었고, 격리 수준을 Serializable로 두어 마지막 한 자리에 동시에 요청이 와도 정원이 넘지 않게 했습니다.",
  pos: { x: 25, y: 50 },
  why: {
    choice: "Serializable 트랜잭션",
    alternative: "SELECT ... FOR UPDATE로 모임 행 잠그기, 또는 인원수 컬럼을 조건부로 증가시키기",
    limit: "충돌하면 한쪽 트랜잭션이 실패합니다. 지금은 재시도가 없어서 사용자에게 오류가 보입니다.",
  },
  code: {
    path: "app/api/groups/[id]/join/route.ts",
    startLine: 6,
    source: lines(
      "export async function POST(req: Request, { params }: Ctx) {",
      "  const { id } = await params;",
      "  const session = await auth();",
      "  if (!session) return fail(401, '로그인이 필요합니다');",
      "",
      "  return prisma.$transaction(async (tx) => {",
      "    const group = await tx.group.findUnique({",
      "      where: { id },",
      "      include: { _count: { select: { members: true } } },",
      "    });",
      "    if (!group) return fail(404, '없는 모임입니다');",
      "    if (group._count.members >= group.capacity)",
      "      return fail(409, '정원이 찼습니다');",
      "",
      "    await tx.member.create({",
      "      data: { groupId: group.id, userId: session.user.id },",
      "    });",
      "    return Response.json({ ok: true });",
      "  }, { isolationLevel: 'Serializable' });",
      "}"
    ),
    notes: [
      { from: 8, to: 9, title: "인증 확인", body: "userId는 요청 본문이 아니라 세션에서 꺼냅니다. 남의 이름으로 참여하는 요청을 막습니다." },
      { from: 11, to: 15, title: "확인과 저장을 한 묶음으로", body: "인원 확인과 저장 사이에 다른 요청이 끼어들면 정원이 넘습니다. 그래서 트랜잭션으로 묶었습니다." },
      { from: 16, to: 23, title: "확인 후 저장", body: "대상이 없으면 404, 정원이 찼으면 현재 상태와의 충돌을 뜻하는 409를 돌려줍니다. 통과한 요청만 참여자로 저장합니다." },
      { from: 24, to: 24, title: "격리 수준", body: "PostgreSQL 기본값인 Read Committed에서는 두 트랜잭션이 같은 인원수를 읽을 수 있습니다. Serializable은 그런 충돌을 감지해 하나를 실패시킵니다." },
    ],
  },
  questions: [
    {
      id: "join-1",
      q: "정원이 1자리 남았을 때 두 명이 동시에 누르면 어떻게 되나요?",
      weak: "if문으로 정원을 확인하니까 한 명만 들어가요.",
      strong: "확인만으로는 둘 다 통과할 수 있는 경쟁 상태가 생깁니다. Serializable 트랜잭션으로 묶어서 DB가 충돌을 감지하면 하나를 실패시킵니다. 실패한 쪽의 재시도 처리는 아직 없어서 개선 대상입니다.",
      followUp: "트래픽이 많아지면 Serializable의 단점은 뭔가요?",
    },
  ],
};

const createApi: MapNode = {
  id: "create",
  name: "모임 만들기",
  tech: "POST /api/groups",
  summary: "입력값을 검증하고 모임을 생성합니다.",
  pitch:
    "zod 스키마로 입력을 검증한 뒤에만 DB에 저장합니다. 프론트 검증은 편의용이고, 서버 검증이 실제 방어선입니다.",
  pos: { x: 75, y: 50 },
  code: {
    path: "app/api/groups/route.ts",
    startLine: 5,
    source: lines(
      "const schema = z.object({",
      "  title: z.string().min(2).max(40),",
      "  capacity: z.number().int().min(2).max(30),",
      "});",
      "",
      "export async function POST(req: Request) {",
      "  const session = await auth();",
      "  if (!session) return fail(401, '로그인이 필요합니다');",
      "",
      "  const parsed = schema.safeParse(await req.json());",
      "  if (!parsed.success) return fail(400, '입력값을 확인하세요');",
      "",
      "  const group = await prisma.group.create({",
      "    data: { ...parsed.data, ownerId: session.user.id },",
      "  });",
      "  return Response.json(group, { status: 201 });",
      "}"
    ),
    notes: [
      { from: 5, to: 8, title: "입력 규칙", body: "제목 길이와 정원 범위를 한곳에 선언합니다." },
      { from: 14, to: 15, title: "서버 검증", body: "safeParse는 예외를 던지지 않고 결과를 돌려줍니다. 정의하지 않은 필드는 제거됩니다." },
      { from: 18, to: 18, title: "대량 할당 방지", body: "검증을 통과한 필드만 펼치고 ownerId는 서버가 정합니다." },
    ],
  },
  questions: [
    {
      id: "create-1",
      q: "프론트에서 이미 검증하는데 서버에서 또 검증하는 이유는요?",
      weak: "혹시 몰라서 한 번 더 했어요.",
      strong: "API는 브라우저 없이도 호출할 수 있어서 프론트 검증은 우회됩니다. 데이터 무결성은 서버가 책임져야 하고, zod는 모르는 필드를 제거해 ownerId 같은 값의 주입도 막습니다.",
    },
  ],
};

/* ───────────── 인증 ───────────── */

const oauth: MapNode = {
  id: "oauth",
  name: "GitHub 로그인",
  tech: "Auth.js",
  summary: "GitHub 계정으로 로그인하고 사용자 정보를 저장합니다.",
  pitch:
    "비밀번호를 직접 보관하지 않으려고 OAuth를 썼습니다. GitHub이 본인 확인을 하고, 우리는 세션만 관리합니다.",
  pos: { x: 50, y: 50 },
  why: {
    choice: "GitHub OAuth + DB 세션",
    alternative: "이메일/비밀번호 직접 구현, JWT 세션",
    limit: "GitHub 계정이 없는 사용자는 가입할 수 없습니다.",
  },
  code: {
    path: "auth.ts",
    startLine: 1,
    source: lines(
      "export const { handlers, auth } = NextAuth({",
      "  adapter: PrismaAdapter(prisma),",
      "  providers: [GitHub],",
      "  session: { strategy: 'database' },",
      "  callbacks: {",
      "    session({ session, user }) {",
      "      session.user.id = user.id;",
      "      return session;",
      "    },",
      "  },",
      "});"
    ),
    notes: [
      { from: 2, to: 2, title: "어댑터", body: "사용자, 계정, 세션을 우리 DB 테이블에 저장합니다." },
      { from: 4, to: 4, title: "DB 세션", body: "쿠키에는 세션 식별자만 있습니다. 요청마다 DB를 조회하는 대신 세션을 즉시 무효화할 수 있습니다." },
      { from: 6, to: 9, title: "사용자 ID 노출", body: "API에서 session.user.id를 쓸 수 있도록 세션에 담습니다." },
    ],
  },
  questions: [
    {
      id: "oauth-1",
      q: "JWT 세션과 DB 세션 중 왜 DB 세션을 골랐나요?",
      weak: "JWT보다 DB가 더 안전하다고 해서요.",
      strong: "DB 세션은 서버에서 삭제하면 바로 로그아웃시킬 수 있습니다. 대신 요청마다 조회 비용이 듭니다. 지금 규모에서는 비용보다 즉시 무효화가 중요하다고 판단했습니다.",
      followUp: "사용자가 100배로 늘면 어떻게 하시겠어요?",
    },
    {
      id: "oauth-2",
      q: "OAuth 로그인 흐름을 설명해 주세요.",
      weak: "버튼을 누르면 GitHub이 로그인해 줘요.",
      strong: "사용자를 GitHub으로 보내 동의를 받으면, 콜백 주소로 일회용 코드가 돌아옵니다. 서버가 그 코드와 client secret으로 액세스 토큰을 교환하고, 사용자 정보를 읽어 우리 세션을 만듭니다.",
    },
  ],
};

/* ───────────── DB ───────────── */

const schema: MapNode = {
  id: "schema",
  name: "데이터 모델",
  tech: "Prisma schema",
  summary: "사용자, 모임, 참여 관계를 정의합니다.",
  pitch:
    "사용자와 모임은 다대다 관계라 Member 테이블을 두었습니다. (userId, groupId) 유니크 제약으로 중복 참여를 DB 차원에서 막습니다.",
  pos: { x: 50, y: 50 },
  code: {
    path: "prisma/schema.prisma",
    startLine: 14,
    source: lines(
      "model Group {",
      "  id        String   @id @default(cuid())",
      "  title     String",
      "  capacity  Int",
      "  status    Status   @default(OPEN)",
      "  ownerId   String",
      "  members   Member[]",
      "  createdAt DateTime @default(now())",
      "",
      "  @@index([status, createdAt])",
      "}",
      "",
      "model Member {",
      "  userId  String",
      "  groupId String",
      "  group   Group  @relation(fields: [groupId], references: [id])",
      "",
      "  @@id([userId, groupId])",
      "}"
    ),
    notes: [
      { from: 23, to: 23, title: "복합 인덱스", body: "목록 화면이 status로 거르고 createdAt으로 정렬하므로 그 순서대로 인덱스를 만들었습니다." },
      { from: 26, to: 29, title: "연결 테이블", body: "사용자와 모임의 다대다 관계를 표현합니다." },
      { from: 31, to: 31, title: "복합 기본키", body: "같은 사용자가 같은 모임에 두 번 들어갈 수 없습니다." },
    ],
  },
  questions: [
    {
      id: "schema-1",
      q: "인덱스를 왜 (status, createdAt) 순서로 걸었나요?",
      weak: "자주 쓰는 컬럼이라 걸었어요.",
      strong: "status를 등호 조건으로 좁힌 뒤 createdAt 순서대로 읽으면 별도 정렬이 필요 없습니다. 순서를 뒤집으면 필터에 인덱스를 효율적으로 쓰기 어렵습니다. 대신 쓰기 때 인덱스 갱신 비용이 늘어납니다.",
    },
    {
      id: "schema-2",
      q: "모임 인원수를 Group 컬럼으로 저장하지 않은 이유는요?",
      weak: "생각을 안 해봤어요.",
      strong: "Member 행을 세면 항상 정확합니다. 컬럼으로 두면 읽기는 빨라지지만 참여와 탈퇴 때마다 함께 갱신해야 해서 불일치 위험이 생깁니다. 조회가 병목이 되면 그때 도입하겠습니다.",
    },
  ],
};

/* ───────────── 전체 ───────────── */

const sample: MapNode = {
  id: "root",
  name: "모여봐",
  tech: "Next.js, Prisma, PostgreSQL",
  summary: "스터디 모임을 만들고 정원 안에서 참여하는 웹 서비스입니다.",
  pitch:
    "모여봐는 스터디 모임 모집 서비스입니다. Next.js 하나로 화면과 API를 구성했고, PostgreSQL에 Prisma로 접근합니다. 로그인은 GitHub OAuth이고, 신경 쓴 부분은 마지막 자리에 동시 참여가 몰려도 정원이 넘지 않게 한 것입니다.",
  pos: { x: 50, y: 50 },
  why: {
    choice: "Next.js 단일 저장소",
    alternative: "React 프론트와 별도 백엔드 서버(Express, Spring 등)",
    limit: "화면과 API를 따로 확장하거나 배포하기 어렵습니다.",
  },
  edges: [
    { from: "web", to: "api", label: "HTTP 요청" },
    { from: "web", to: "db", label: "목록 조회" },
    { from: "api", to: "auth", label: "세션 확인" },
    { from: "api", to: "db", label: "트랜잭션" },
    { from: "auth", to: "db", label: "세션 저장" },
  ],
  questions: [
    {
      id: "root-1",
      q: "프로젝트를 1분 안에 소개해 주세요.",
      weak: "스터디 모집 사이트인데, AI랑 같이 만들었고 로그인이랑 게시판 기능이 있어요.",
      strong: "문제, 구조, 가장 어려웠던 결정 순서로 말합니다. “스터디 모집 서비스입니다. Next.js로 화면과 API를 만들고 PostgreSQL을 씁니다. 가장 신경 쓴 건 동시 참여 때 정원 초과를 막는 것이었고, 트랜잭션 격리 수준으로 해결했습니다.”",
    },
    {
      id: "root-2",
      q: "AI 도구로 만들었다면, 본인이 직접 판단한 부분은 무엇인가요?",
      weak: "대부분 AI가 해줬고 저는 요청만 했어요.",
      strong: "초안은 AI로 만들었지만, 동시 참여 문제를 확인하고 트랜잭션을 적용한 이유와 한계를 설명할 수 있습니다. 실제로 겪고 검증한 사례 하나를 구체적으로 말하는 것이 핵심입니다.",
    },
  ],
  children: [
    {
      id: "web",
      name: "화면",
      tech: "React, App Router",
      summary: "사용자가 보는 페이지와 버튼입니다.",
      pitch:
        "기본은 서버 컴포넌트로 만들고, 클릭처럼 상호작용이 필요한 부분만 클라이언트 컴포넌트로 분리했습니다.",
      pos: { x: 18, y: 24 },
      children: [feed, joinButton],
      edges: [{ from: "feed", to: "join-button", label: "카드 안에 포함" }],
      questions: [
        {
          id: "web-1",
          q: "서버 컴포넌트와 클라이언트 컴포넌트를 어떤 기준으로 나눴나요?",
          weak: "에러가 나면 'use client'를 붙였어요.",
          strong: "상태, 이벤트, 브라우저 API가 필요하면 클라이언트, 나머지는 서버입니다. 클라이언트 경계는 트리의 아래쪽에 작게 두어 번들을 줄였습니다.",
        },
      ],
    },
    {
      id: "api",
      name: "API",
      tech: "Route Handlers",
      summary: "데이터를 바꾸는 요청을 처리합니다.",
      pitch:
        "쓰기 요청은 모두 Route Handler를 거칩니다. 인증, 입력 검증, DB 반영 순서로 처리합니다.",
      pos: { x: 76, y: 24 },
      children: [joinApi, createApi],
      edges: [{ from: "create", to: "join", label: "만든 모임에 참여" }],
      questions: [
        {
          id: "api-1",
          q: "API 요청 하나가 들어오면 어떤 순서로 처리되나요?",
          weak: "받아서 DB에 저장해요.",
          strong: "세션으로 인증하고, 입력을 검증하고, 권한과 비즈니스 규칙을 확인한 뒤 DB에 반영합니다. 실패 단계마다 401, 400, 409처럼 다른 상태 코드를 돌려줍니다.",
        },
      ],
    },
    {
      id: "auth",
      name: "인증",
      tech: "Auth.js, GitHub",
      summary: "누가 요청했는지 확인합니다.",
      pitch: "GitHub OAuth로 로그인하고, 세션은 DB에 저장합니다.",
      pos: { x: 82, y: 76 },
      children: [oauth],
      questions: [
        {
          id: "auth-1",
          q: "인증과 인가의 차이를 이 프로젝트로 설명해 주세요.",
          weak: "둘 다 로그인 관련이에요.",
          strong: "인증은 세션으로 누구인지 확인하는 것이고, 인가는 그 사람이 이 작업을 해도 되는지 판단하는 것입니다. 예를 들어 모임 삭제는 로그인뿐 아니라 ownerId가 본인인지 확인해야 합니다.",
        },
      ],
    },
    {
      id: "db",
      name: "데이터베이스",
      tech: "PostgreSQL, Prisma",
      summary: "모임, 사용자, 세션을 저장합니다.",
      pitch:
        "관계와 제약이 중요한 데이터라 관계형 DB를 선택했습니다.",
      pos: { x: 30, y: 76 },
      children: [schema],
      questions: [
        {
          id: "db-1",
          q: "MongoDB 대신 PostgreSQL을 쓴 이유는요?",
          weak: "추천받아서 썼어요.",
          strong: "사용자와 모임이 다대다 관계이고, 정원 제한처럼 정합성이 중요합니다. 트랜잭션과 제약 조건을 기본으로 쓸 수 있는 관계형 DB가 맞았습니다.",
        },
      ],
    },
  ],
};

/** 지금 보고 있는 지도. 결과 파일을 불러오면 바뀌고, 새로고침하면 예시로 돌아온다. */
export let project = sample;
export const openProject = (map: MapNode | null) => {
  project = map ?? sample;
};
export const isExample = () => project === sample;

/** 주소(id 배열)를 따라 노드 경로를 돌려준다. 맨 앞은 항상 전체 구조. */
export function trail(ids: string[]): MapNode[] {
  const out = [project];
  for (const id of ids) {
    const next = out[out.length - 1].children?.find((c) => c.id === id);
    if (!next) break;
    out.push(next);
  }
  return out;
}

export function allNodes(node: MapNode = project, path: string[] = []): { node: MapNode; path: string[] }[] {
  return [
    { node, path },
    ...(node.children ?? []).flatMap((c) => allNodes(c, [...path, c.id])),
  ];
}
