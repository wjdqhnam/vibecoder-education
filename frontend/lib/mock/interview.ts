import { allNodes } from "./data";
import type { InterviewItem, Question } from "../types";

export type Point = {
  label: string;
  /** 시연용 판정: 공백을 지운 소문자 답변에 이 단어가 있으면 짚은 것으로 본다. */
  match: RegExp;
  why: string;
  follow: string;
};

export type Item = { q: Question; path: string[]; where: string; points: Point[] };

const rubric: [string, Point[]][] = [
  [
    "root-1",
    [
      { label: "어떤 서비스인지", match: /스터디|모임|모집/, why: "문제를 먼저 말해야 나머지가 이해됩니다.", follow: "그래서 누가, 무엇을 하려고 쓰는 서비스인가요?" },
      { label: "기술 구성", match: /next|넥스트|postgre|포스트그레|prisma|프리즈마|리액트|react/, why: "어떤 기술로 어떻게 나눴는지가 다음 질문의 출발점입니다.", follow: "화면, 서버, 데이터베이스는 각각 무엇으로 만들었나요?" },
      { label: "가장 어려웠던 결정", match: /동시|정원|트랜잭션|격리|어려|신경/, why: "면접관은 직접 고민한 지점을 듣고 싶어 합니다.", follow: "만들면서 가장 신경 쓴 문제는 무엇이었나요?" },
    ],
  ],
  [
    "join-1",
    [
      { label: "경쟁 상태가 생기는 이유", match: /경쟁|둘다|두명다|레이스|동시에(조회|읽|통과)|초과/, why: "if문 확인만으로는 두 요청이 모두 통과할 수 있습니다.", follow: "if문으로 정원을 확인하는데 왜 문제가 생길 수 있죠?" },
      { label: "트랜잭션과 격리 수준", match: /트랜잭션|serializable|시리얼라이저블|직렬|격리|잠금|락/, why: "실제로 무엇이 막아 주는지 말해야 합니다.", follow: "그 문제를 코드에서는 무엇으로 막았나요?" },
      { label: "남은 한계", match: /재시도|실패|한계|오류|에러|성능/, why: "한계를 아는지가 깊이를 가릅니다.", follow: "충돌이 감지된 요청은 어떻게 되나요? 아쉬운 점은 없나요?" },
    ],
  ],
  [
    "feed-2",
    [
      { label: "N+1의 정의", match: /추가(쿼리|조회)|마다|여러번|21번|스물한|n번/, why: "목록 1번에 항목 수만큼 쿼리가 더 나가는 문제입니다.", follow: "쿼리가 몇 번 나가기에 문제라고 하는 건가요?" },
      { label: "해결한 방법", match: /count|카운트|include|인클루드|함께|한번에|조인/, why: "이 코드에서 쓴 방법을 짚어야 합니다.", follow: "이 목록 화면에서는 인원수를 어떻게 가져왔나요?" },
    ],
  ],
  [
    "oauth-1",
    [
      { label: "즉시 무효화", match: /삭제|무효|로그아웃|강제|만료시/, why: "DB 세션의 가장 큰 장점입니다.", follow: "DB 세션이면 할 수 있는데 JWT로는 어려운 일이 뭔가요?" },
      { label: "치르는 비용", match: /비용|조회|부하|느|성능/, why: "장점만 말하면 선택한 것이 아니라 외운 것처럼 들립니다.", follow: "그 선택 때문에 치르는 비용은 무엇인가요?" },
    ],
  ],
  [
    "create-1",
    [
      { label: "프론트 검증은 우회 가능", match: /우회|직접(호출|요청)|api를?직접|브라우저없|조작|postman|포스트맨/, why: "서버 검증이 필요한 근본 이유입니다.", follow: "프론트에서 막았는데 어떻게 잘못된 값이 들어올 수 있죠?" },
      { label: "서버가 지키는 것", match: /무결|zod|조드|스키마|ownerid|주입|제거|서버(가|에서)책임/, why: "서버 검증이 구체적으로 무엇을 지키는지 말해야 합니다.", follow: "서버의 검증은 이 코드에서 무엇을 지켜 주나요?" },
    ],
  ],
  [
    "root-2",
    [
      { label: "직접 확인한 문제", match: /동시|정원|확인|검증|테스트|발견/, why: "구체적인 사례 하나가 가장 설득력 있습니다.", follow: "AI가 만든 코드에서 본인이 직접 확인한 문제가 있나요?" },
      { label: "판단의 근거", match: /이유|때문|그래서|판단|선택|적용/, why: "무엇을 왜 골랐는지가 본인의 몫입니다.", follow: "그때 왜 그 방법을 선택했나요?" },
    ],
  ],
];

export const items: Item[] = rubric.map(([id, points]) => {
  for (const { node, path } of allNodes()) {
    const q = node.questions.find((x) => x.id === id);
    if (q) return { q, path, where: node.name, points };
  }
  throw new Error("질문을 찾을 수 없습니다: " + id);
});

/** 실제 분석 결과의 면접 항목. 질문은 지도에서 id로 찾고, 못 찾은 항목은 뺀다. */
export function realItems(interview: InterviewItem[]): Item[] {
  const nodes = allNodes();
  return interview.flatMap((item) => {
    const found = nodes.find(({ node }) => node.questions.some((q) => q.id === item.questionId));
    const q = found?.node.questions.find((x) => x.id === item.questionId);
    if (!found || !q) return [];
    const points = item.points.map((p) => {
      const words = p.keywords.filter(Boolean).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      // 서버 판정이 실패했을 때 쓰는 단어 판정. 단어가 없으면 아무것도 맞지 않는다
      return { label: p.label, why: p.why, follow: p.follow, match: new RegExp(words.length ? words.join("|") : "$^") };
    });
    return [{ q, path: item.path, where: found.node.name, points }];
  });
}

export function judge(item: Item, said: string): boolean[] {
  const t = said.toLowerCase().replace(/\s/g, "");
  return item.points.map((p) => p.match.test(t));
}
