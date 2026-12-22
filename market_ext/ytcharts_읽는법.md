# 유튜브 차트(charts.youtube.com) 읽는 법

> **막혔을 때(403 · 빈 화면 · 캡차 · 로그인 창):** 공통 대응표 `market_ext/막혔을_때.md` 를 봐요.

> 만든 날: 2026-12-08 · 총괄 결정(사용자 "진행해줘") · 작성 총괄 비서 2 · 검토 `유튜브차트_검토.md`
> 정기 읽기(예약 작업)는 **사용자 확인 뒤 총괄이 붙여요.** 그 전에는 총괄이 시킨 회차만 읽어요.

## 무엇을 읽나 (한 회차 · 11쪽)
1. 3나라 홈(US · KR · IN · 12/14 사용자 지시 '글로벌로') `https://charts.youtube.com/us` · `/kr` · `/in` → 맨 위 소식 카드(news)를 나라마다 읽고 줄마다 `country`("US"/"KR"/"IN") 를 적어요. 화면 글자 그대로(IN 이 안 열리면 우회하지 않고 그 사실만 적어요 · 12/14 에는 정상으로 열림)
2. 5개국(US · KR · JP · BR · GB)마다 주간 차트 2개
   - Shorts 노래 `https://charts.youtube.com/charts/TopShortsSongs/<나라 소문자>/weekly`
   - 노래 `https://charts.youtube.com/charts/TopSongs/<나라 소문자>/weekly`
- 화면에 보이는 줄을 모두 적어요(보통 Shorts 50 · 노래 100). 더 누르거나 펼치지 않아요.
   - **뮤직비디오 주간(12/8 저녁 사용자 · 월요일 회차에 더함):** `https://charts.youtube.com/charts/TopVideos/<나라>/weekly` → chart `top_videos` · period `weekly` (5쪽 더 · 한 회차 16쪽)

## 새 주 확인 (12/21 사용자 '유튜브 차트 갱신 빈도가 너무 적어요 · 더 자주' · 로그인 없음 · 한 쪽 더)
- 주간 차트는 사이트가 **일주일에 한 번** 새 주(금~목)로 바꿔요. 그런데 우리는 월요일에만 읽어서 새 주가 올라와도 최대 3~4일 늦게 화면에 들어갔어요(12/21 화면이 '12월 4–10'을 보이던 까닭).
- **매일 9시 회차(월요일 빼고 · 놓치면 13시)** 맨 앞에서 `https://charts.youtube.com/charts/TopShortsSongs/us/weekly` **한 쪽만** 열어 위 기간 글자(`range`)를 봐요.
  - 이 기간이 `market_ext/ytcharts_*.json` 의 weekly 차트 중 **가장 최근에 저장된 `range` 보다 새로우면**: 그날 안에 주간 전체(Shorts 노래 · 노래 · 뮤직비디오 주간 · 5나라 15쪽)와 3나라 홈 소식을 이어서 읽어 같은 날 파일에 저장해요. 새 주 읽기는 그날 한 번만(다음 회차 · 13시 대안은 건너뜀).
  - 같거나 못 읽으면 아무것도 더 열지 않고 매일 짧은 회차로(막힘이면 `막혔을_때.md` 순서 · 우회 없음).
- 월요일 회차는 그대로 주간 전체를 읽어요(새 주가 이미 있으면 그날 읽은 것으로 침 · 같은 주를 두 번 읽지 않음).
- 읽는 양 변화: 새 주가 없는 날 +1쪽 · 새 주가 있는 날 +16쪽(주 1번) → 주간 자료가 새 주 발행 하루 안에 화면에 들어가요. 로그인해서 읽는 양은 늘지 않아요(공개 화면).

## 매일 짧은 회차 (12/8 저녁 사용자 '인기 급상승 · 뮤비가 매력적' · 매일 9시(놓치면 13시) 비서 2 · 약 10쪽 · 약 4분)
- 5개국(US · KR · JP · BR · GB)마다 2쪽:
  - 인기 급상승 `https://charts.youtube.com/charts/TrendingVideos/<나라>/RightNow` → chart `trending` · period `now`
  - 뮤직비디오 일간 `https://charts.youtube.com/charts/TopVideos/<나라>/daily` → chart `top_videos` · period `daily`
- 읽는 자리 · 지킬 것은 위와 같아요(쪽 사이 15초 · 재생 금지 · /youtubei/ · /api/ 안 부름). 인기 급상승은 오르내림 · 지속기간 칸이 없을 수 있어요(없으면 null). 조회수 · 올린 날 칸이 보이면 그대로.
- 저장: 같은 `market_ext/ytcharts_날짜.json` 의 charts 에 더해요(월요일이면 주간 차트와 한 파일).
- 첫 회차(12/8 18:24~18:29)에서 본 것: 인기 급상승은 나라별 **30줄** · 주소가 `/RightNow` 없이 바뀌어도 정상 · 어제 순위 · 머문 기간 칸은 '-' · '0' 이고 조회수는 거의 '<10K' 로 가려져 `prev_rank` · `weeks_on_chart` · `views` · `trend` 를 null 로 둬요(화면의 오름 숫자는 순위를 되풀이할 뿐). 기간 글자(range)는 둘 다 null. 뮤비 일간은 나라별 **100줄** · 머리글 4칸 = 발매일 · 어제 · 차트에 머문 기간(일) · '주간 조회수'라고 적힌 칸.

## 지킬 것
- **앱 내장 브라우저만** 써요. 로그인은 필요 없어요.
- **쪽 사이 15초 이상** 기다려요.
- **소리 끄기:** 페이지를 연 직후마다 `ops_check/browser_mute.js` 를 실행해요(`브라우저_소리.json` mute true 일 때). 재생 · 소리 버튼은 누르지 않아요.
- **멈추는 때:** 로그인 · 확인 창 · 캡차 · '비정상 트래픽' 화면이 나오면 그 자리에서 멈춰요. 읽은 데까지만 저장하고 총괄에 한 줄 알려요.
- **부르지 않는 것:** robots.txt 가 막은 `/youtubei/` · `/api/` 는 부르지 않아요. 화면(DOM)에 이미 그려진 글자만 읽어요.
  - YouTube API 할당량과 Apify 는 쓰지 않아요(비용 0).
- **탭:** 내가 연 탭만 닫아요.

## 화면에서 읽는 자리 (2026-12-08 확인)
- 줄: `ytmc-entry-row`(shadow 안) · 순위 `#rank` · 오르내림 `#rank-trend .rank-trend-delta`
  - 오르내림 class: `new-item` · `unchanged` · 오름 · 내림
- 제목 `#entity-title` · 가수 `.artistName` · 영상 주소는 제목의 `endpoint` 속성 JSON 의 `urlEndpoint.url` · 그림 `img#thumbnail` src
- 숫자 칸 `.metric`. 순서는 표 머리(`ytmc-chart-table-v2` 의 `.table-header-metric`)와 같아요.
  - 머리: 발매일 · 지난주 · 차트 지속기간(주) · 주간 조회수
  - 좁은 화면에서는 뒤 두 칸이 안 보여도 글자는 들어 있어요.
  - **Shorts 노래 차트에도 주간 조회수 칸이 있어요.**
- 기간: 화면 위 '11월 27 – 12월 3, 2026' 글자 → `range`

## 저장
`market_ext/ytcharts_날짜.json`
```
{"date":"YYYY-MM-DD","source":"charts.youtube.com","read_at":"…+09:00",
 "charts":[{"chart":"shorts_songs|songs","country":"US","period":"weekly","range":"11월 27 – 12월 3, 2026","read_at":"…","url":"…",
   "rows":[{"rank","prev_rank","trend","weeks_on_chart","title","artist","url","views","views_text","release_date","cover"}]}],
 "news":[{"kind","text","url"}],
 "blocked":[{"what","seen","action"}]}
```
- `chart`: `shorts_songs`(TopShortsSongs) · `songs`(TopSongs). 다른 차트를 더하면 `music_videos`(TopVideos) · `artists`(TopArtists) · `trending`(TrendingVideos)으로 써요.
- `prev_rank`: 지난주 순위예요. '-'(새로 들어옴)이면 null 이에요.
- `trend`: 'new' · 'same' · 'up N' · 'down N' 처럼 화면 그대로 바꿔 적어요.
- `views`: '1,234,567' → 1234567 이에요. **'<10K' 처럼 정확하지 않으면 null** 이고 글자는 `views_text` 에 남겨요.
- `url`: `https://www.youtube.com/watch?v=…`
- `cover`: 그림 src 를 통째로 적어요(자르지 않음 · 없으면 null).
- `news`(3나라 홈 소식 카드 · 줄마다 `country`): `kind` 는 카드 머리 글자(예: '주간 최고 순위 데뷔' · '최장 기록' · '인기 급상승' · '최고 급상승' · '차트 싹쓸이'), `text` 는 본문, `url` 은 'View chart' 가 가리키는 차트 주소예요(없으면 null). **(12/15 사용자 승인) 소식 카드의 'View chart' 링크 · 카드 클릭 주소를 화면에서 읽어 `url` 에 꼭 적어요**(카드 안 링크의 href 만 읽기 · 클릭 · 이동은 하지 않기 · 상대 주소면 `https://charts.youtube.com` 을 앞에 붙임 · 정말 없으면 null → 대시보드가 곡 영상 · 분류별 차트로 추정해 연결).

## 시각 · 원문 숫자 (총괄 2026-12-08 · 조회수 신뢰도)
- 맨 위에 `read_at`(회차를 시작한 시각), 차트마다 `read_at`(그 화면을 읽은 시각)을 적어요. 모양은 `YYYY-MM-DDTHH:MM+09:00`(분까지)예요.
- 사이트가 적어 둔 기간('11월 27 – 12월 3, 2026')은 `range` 에 그대로 적어요. 우리가 읽은 시각과 다른 값이에요.
- 숫자는 늘 두 칸이에요: 바꾼 숫자(`views`) + 화면 글자 그대로(`views_text`). 못 읽었으면 0 이 아니라 null 이에요.

## 넘기기
- 저장한 뒤 키워드 세션에 파일 이름을 알려요 → `data/market/` 로 올림 → 대시보드가 표시해요.
- 길 한 줄: `ops_check/넘겨주기_지도.md`(총괄이 더함).

- **줄마다 `at`(2026-12-08 총괄 지시):** 모든 줄에 읽은 시각 `at` 을 분까지 `+09:00` 로 남겨요(예: `2026-12-08T20:00+09:00`). 보이는 조회 · 재생수는 글자(`views_text`) 그대로 + 숫자(`views` · 만=1만 · 천=1천 · 억=1억 · K/M/B)로 같이 적어요. `<10K` 처럼 범위만 보이면 `views` 는 null.
