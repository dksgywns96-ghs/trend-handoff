# HypeAuditor 읽는 법 (주 1번 · 월요일 · 비용 0)

- **막혔을 때:** 403 · 빈 화면 · 캡차 · 로그인 벽이면 [막혔을_때.md](막혔을_때.md) 의 대응표를 따라요.

> 처음 만듦: 2026-12-08 · 총괄 비서 1 · 총괄 검토(robots 확인)

## 무엇
HypeAuditor 의 **나라 × 분야 Instagram 인기 계정 순위**예요. 가입 없이 페이지마다 50개가 보여요. Instagram 탭의 '나라 칩' 자료로 써요.
- 영상 순위가 아니라 '어떤 계정이 뜨는가'예요. 순위는 팔로워 · 참여로 매겨서 천천히 바뀌어요.

## 지킬 것
- 주소는 **영어판 `https://hypeauditor.com/top-instagram-{분야}-{나라}/` 만** 써요. robots 가 `/ko/ · /ja/ · /zh/` 와 `?` 붙은 주소를 막아요.
- 페이지 사이 10초 이상(실제 12초) · 한 회차 19페이지.
- 로그인 · 가입 · 캡차 · 유료 벽(`Just a moment` 등)이 나오면 그 자리에서 멈추고 읽은 데까지만 저장해요.

## 읽을 페이지 (19개)
| 나라 | 주소 이름 | 분야 |
|---|---|---|
| KR · US · BR · JP · ID | south-korea · united-states · brazil · japan · indonesia | `all` + `gaming` + `humor-fun-happiness` |
| IN · MX · TR · GB | india · mexico · turkey · united-kingdom | `all` 만 |

## 순서
1. 페이지는 서버에서 완성된 HTML 로 와요. 그래서 맥에서 브라우저처럼 그 페이지를 받아(`curl` · 보통 브라우저 이름) 12초씩 쉬며 19개를 저장해요. 비교: 내장 브라우저에서는 읽은 자료를 맥으로 옮길 수 없었어요(사이트 보안 설정).
2. 각 페이지의 `<div class="row" …>` 50줄에서 읽어요.
   - 순위(`row-cell rank`)
   - 계정(`/instagram/{username}/` 링크)과 표시 이름
   - 분류(`tag__text` 여러 개)
   - 팔로워(`subscribers`) · 참여(진짜 `authentic` · 평균 `engagement`)
3. `K · M · B` 는 숫자로 바꿔요(×1,000 · ×1,000,000 · ×1,000,000,000).
4. 표시 칸:
   - `field`: Gaming 분야 페이지이거나, 분류에 Gaming · Comics & sketches 가 있으면 true.
   - `our_team`: 계정 이름에 `ghs` 가 들어가면 true.

## 결과 파일
`market_ext/hypeauditor_YYYY-MM-DD.json`
```
{source, collected_at, method, note, countries[],
 lists:[{country:"KR", country_slug, category:"all|gaming|humor", url,
   items:[{rank, username, name, url, categories[], followers, followers_text,
           eng_authentic, eng_avg, field, our_team}]}],
 hashtags:{tool, status, KR:{period, items:[{rank, tag, posts, trend_pct, users}]}},
 blocked:[]}
```
- 키워드 세션이 `data/market/` 으로 올리고, 대시보드 Instagram 탭이 나라 칩으로 보여 줘요.

## 해시태그 도구 (참고)
- `/free-tools/instagram-hashtags-generator/` 는 내장 브라우저에서 나라를 고를 수 있어요(목록이 펼쳐진 뒤 나라 이름을 눌러야 해요).
- 가입 없이 **위 3개만** 보여요(2026-12-08 한국: 광고 · 협찬 · 일상). 나머지는 가입해야 보여요 → 정기 읽기에서는 빼요.

## 2026-12-08 첫 회
- 19페이지 · 950줄 · 막힘 0 · 우리 분야 261줄 · 우리 팀 계정 0.
- 게임 분야 1~5위:
  - 한국: 게임 크리에이터 · e스포츠(T1 · LCK)
  - 미국 · 브라질: Rockstar · Fortnite · PlayStation 같은 공식 계정

## TikTok (2026-12-08 추가 · 주 1번 · 월요일 · Instagram 과 같은 회차)
- 주소: `https://hypeauditor.com/top-tiktok-{나라}/` (영어판만 · robots 는 `/list-tiktok/` 만 막음)
- **분야 페이지가 없어요.** `top-tiktok-gaming-south-korea/` 는 404 이고, 목록 페이지(`/top-tiktok/`)에도 나라 링크 58개만 있어요. 그래서 나라별 '전체' 50만 읽어요.
- 나라 5개: KR(south-korea) · US(united-states) · BR(brazil) · JP(japan) · ID(indonesia) → 5페이지 · 12초 간격 · Instagram 19페이지 뒤에 이어서(합계 24페이지).
- 줄 모양: `<div class="row tiktok-row" …>`. 첫 줄은 머리줄이라 빼요(순위 숫자가 없는 줄).
  - 순위: `row-cell rank` 의 첫 `<span>`(그 옆 숫자는 순위 변화)
  - 아이디: `contributor__content-username` · 이름: `contributor__content-fullname`
  - 팔로워: `subscribers` · 평균: `views-avg` · `likes-avg` · `comments-avg` · `shares-avg`
- 순위는 팔로워 순이 아니에요(HypeAuditor 가 최근 성과로 매김). 그래서 팔로워 30만 계정이 1위일 수도 있어요.
- `field` 는 아이디 · 이름에 game · anime · roblox · minecraft 등이 있으면 true(가볍게 참고) · `our_team` 은 아이디에 ghs.
- 결과: `market_ext/hypeauditor_tiktok_YYYY-MM-DD.json` (`lists:[{country, country_slug, category:"all", url, items:[{rank, username, name, url, followers, followers_text, views_avg, likes_avg, comments_avg, shares_avg, field, our_team}]}]`) → 계정 추적 세션이 yt-dlp 로 모을 '새 계정' 후보로 읽어요.
- 2026-12-08 첫 회: 5페이지 · 250줄 · 막힘 0 · 우리 분야 1(JP theanimemen) · 우리 팀 0.

## 소리 (사용자 지시 2026-12-08)
- 페이지를 연 직후마다 · 영상을 누른 뒤 `ops_check/browser_mute.js` 를 javascript_tool 로 실행해요(루트 `브라우저_소리.json` 의 mute 가 true 일 때 · 기본). 재생 · 소리 켜기 버튼은 누르지 않아요.

## 시각 · 원문 숫자 (총괄 2026-12-08 · 조회수 신뢰도)
- 맨 위에 `read_at`(회차를 시작한 시각) · 목록 · 항목마다 `read_at`: 그 화면을 읽은 시각 `YYYY-MM-DDTHH:MM+09:00`(분까지).
- 사이트가 적어 둔 기준일(예: '데이터 기준일 12/4')은 `data_through` 에 그대로 적어요. 우리가 읽은 시각과 다른 값이에요.
- 숫자는 늘 두 칸: 바꾼 숫자 + 화면 글자 그대로(`*_text`). 못 읽었으면 0 이 아니라 null.
