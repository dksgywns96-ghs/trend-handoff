# 인기 음원 차트 읽는 법 (비서 · 내장 브라우저 · 비용 0)

> 만든 곳: 키워드 랭킹 · 자료 만들기 세션 · 2026-12-08 밤 (총괄 지시 · 사용자 '공식 음원 집계 사이트 적극 활용')
> 언제 · 누가 읽는지는 총괄이 정해요. 이 문서는 **어떻게 · 어떤 모양으로** 남길지만 적어요.

## 지킬 것
- 화면에 보이는 글자만 읽어요. 사이트의 API(`/api/`, `/shazam/v1` · `v3` 등)는 부르지 않아요.
- 로그인 벽 · 캡차 · 유료 벽이 나오면 멈추고 `blocked` 에 까닭을 적어요(우회 X). 닫기(×)가 있는 안내 창은 닫아도 돼요.
- 페이지를 열 때마다 `ops_check/browser_mute.js` 실행(브라우저_소리.json mute=true 일 때) · 재생 · 소리 버튼 X · 끝나면 탭 닫기.
- 쪽 사이 5초 이상 · 한 회차 출처마다 최대 10쪽.

## 출처 키(파일 이름의 `<src>`)
| src | 어디 | 등급 trust | 무엇을 |
|---|---|---|---|
| `shazam` | `https://www.shazam.com/charts/top-200/…` · `/charts/viral/…`(나라: united-states · south-korea · japan · united-kingdom · brazil) | 공식 | 위 50(곡 · 가수) |
| `tiktok_cc` | TikTok Creative Center 인기 음원(`ads.tiktok.com/business/creativecenter/…/music/…`) | 공식 | 나라별 위 20~50 · 로그인 필요하면 멈춤 |
| `tiktok_billboard` | Billboard TikTok Top 50(미국) | 공식 협업 | 위 50 |
| `tokchart` · `soundcharts` | 제3자 TikTok 음원 순위(무료로 보이는 만큼만) | 제3자 | 보이는 줄 |
| `ig_creators` | Instagram `@creators` 주간 트렌드 글(IG 부계정 · 보기만) | 공식 | 글에 나온 오디오(곡 · 가수) |
| `ig_weekly` | 제3자 주간 인기 IG 오디오 글(Metricool · CreatorDB · Later · Buffer 등) | 제3자 | 글에 나온 오디오 |

새 출처를 더할 때는 src 를 영어 소문자 · `_` 로 새로 만들고 `trust` 를 꼭 적어요(키워드 세션이 그대로 받아요).

## 파일
`market_ext/music_<src>_YYYY-MM-DD.json` (예: `music_shazam_2026-12-09.json`) — 생기면 맥 올리기 작업이 바로 올리고, 인기 음원(`music_charts.json`)에 합쳐요(출처마다 14일 안 가장 최근 파일).

```json
{
 "source": "shazam",
 "name": "Shazam 차트",
 "trust": "공식",
 "read_at": "2026-12-09T09:20+09:00",
 "charts": [
  {"chart": "top200", "country": "US", "period": "daily", "url": "https://www.shazam.com/charts/top-200/united-states",
   "read_at": "2026-12-09T09:21+09:00",
   "rows": [{"rank": 1, "title": "곡 이름(화면 그대로)", "artist": "가수", "url": "곡 쪽 주소(있으면)", "cover": "표지 그림 주소(있으면)", "n": null, "nl": null, "change": null}]}
 ],
 "blocked": null
}
```
- `country` 는 US · KR · JP · GB · BR. 나라가 없는 목록이면 `null`.
- `n` · `nl` 은 화면에 숫자가 있을 때만(예: `n: 120000, nl: "동영상 수"`). `change` 는 지난번보다 오른 칸 수(내리면 음수 · 새로 들어오면 "new").
- IG 글처럼 순위가 없으면 나온 차례대로 `rank` 1, 2, 3…
