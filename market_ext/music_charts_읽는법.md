# 음원 차트 읽는 법 (시험 회차 2026-12-08 · 총괄 비서 2)

> 총괄 지시 · 사용자 직접 요청(12/8 저녁). 첫 결과: `market_ext/music_trial_2026-12-08.json`
> 정기 읽기(월요일 차트 회차에 붙이기)는 총괄이 이 결과를 보고 정해요.

## 공통 규칙
- **앱 내장 브라우저만** 써요. 페이지를 열 때마다 `ops_check/browser_mute.js` 를 실행해요(`🔇 muted N`). 재생 · 소리 단추는 누르지 않아요.
- **보기만** 해요. 가입 · 로그인 · 좋아요 · 팔로우 · 저장은 하지 않아요.
- 페이지 사이에 10초를 쉬어요.
- 로그인 벽 · 캡차 · 유료 벽이 나오면 그 사이트는 멈추고 `blocked` 에 까닭을 적어요(우회 금지).
- API · Apify 는 부르지 않아요(비용 0).
- 끝나면 내 탭을 닫아요.
- **숫자는 두 칸**에 적어요: 바꾼 숫자(`views` · `videos_per_day` · `reels`)와 화면 글자 그대로(`*_text`). 못 읽으면 0 이 아니라 `null` 이에요.

## 저장 모양
```
{"date","kind":"music_trial","read_at","by","note",
 "sites":[{"site","url","trust":"공식|공식 협업|제3자","country","period","read_at","minutes","login_needed",
   "rows":[{"rank","title","artist", …사이트별 숫자…, "cover","url"}],
   "blocked":"까닭(없으면 빠지거나 '무료 한도' 설명)"}]}
```

## 사이트마다 (12/8 결과)
| 사이트 | 결과 | 길(주소) | 걸린 시간 | 로그인 | 읽는 곳 · 메모 |
|---|---|---|---|---|---|
| TikTok Creative Center 인기 음원(공식) | ⛔ | `ads.tiktok.com/business/creativecenter/inspiration/popular/music/…` | 1분 | **필요** | 로그인하지 않으면 음원 탭이 없고 해시태그 화면(위 4개)으로 되돌아가요. 사용자가 내장 브라우저에서 TikTok One 에 로그인해 두면 다시 시험해 볼 수 있어요. |
| Billboard · TikTok Billboard Top 50(공식 협업) | ⛔ | `billboard.com/charts/tiktok-billboard-top-50/` | 0.5분 | – | 차트는 아직 있어요. 다만 자동 접속을 `tollbit.billboard.com` 으로 돌려 **402 유료 벽**(AI 접속 요금)이 나와요. 우회하지 않아요. |
| Shazam 차트(공식) | ⛔ | `shazam.com/charts/top-200/world` | 1분 | – | 사이트 전체가 `405 Not allowed`(인천 캐시 서버)예요. 한국에서 웹 차트가 막힌 것으로 보여요. |
| tokchart(제3자) | ✅ | 세계 `tokchart.com/tiktok-trending-songs` · 미국 `…/united-states` · 영국 `…/uk` · 브라질 `tokchart.com/pt-br/musicas-do-tiktok` | 쪽당 약 40초 | 없음 | `table tbody tr` 한 줄 = 한 곡이에요. 칸: 순위 · 곡/가수 · 장르 · 하루 영상 수 · 7일 성장 · Spotify 오르내림. 표지는 Apple(mzstatic)이에요. **무료는 위 20곡 중 10곡만** 보여요. 한국 · 일본 차트는 없어요. 곡 주소도 없어요(`url` null). |
| soundcharts TikTok(제3자) | ✅(세계만) | `soundcharts.com/en/charts/tiktok/worldwide` | 3분 | 없음 | `a.rank` 한 줄 = 한 곡이에요. 칸: `.rank__position` · `.rank__name` · `.rank__artists` · `.rank__spins`(예: '2.3M' 조회) · 표지 · 곡 주소. 오르내림은 `evolution-up/down/equal/new/re` 이고, 위 20곡이 다 보여요. **나라 페이지(한국 · 미국 · 일본 · 영국 · 브라질)는 사이트 자체가 404**예요(링크를 눌러도 같음). |
| Instagram @creators(공식) | ⛔ | `instagram.com/creators/`(부계정 daram_gh) | 1.5분 | 필요(daram_gh 로그인됨) | 최근 글 12개(11/23~12/8)에 노래 · 트렌드 글이 없어요. 하이라이트에도 트렌드 칸이 없어요. 스토리는 열면 재생돼서 보지 않았어요. |
| metricool(제3자) | ✅ | `metricool.com/trending-instagram-songs/`(옛 `/instagram-trending-songs/` 는 404) | 1.5분 | 없음 | 글 안의 `#1. 곡 – 가수` 10곡이에요. 각 곡 링크가 IG 음원 페이지(`instagram.com/reels/audio/<id>/`)예요. 표지 · 나라 표시는 없어요(스페인 회사라 스페인 노래가 많아요). 글 날짜는 매주 바뀌어요(이번엔 12/2). |
| CreatorDB(제3자) | ✅(오래됨) | `creatordb.app/free-tools/trending-instagram-audio/`(옛 주소 404) | 2분 | 없음 | 표 14곡이에요. 칸: 곡 · 가수 · 트렌드 형식 · Heat · 오름세 · 다른 차트 순위(미국) · 릴스 수. 예시 릴스 주소와 썸네일이 있어요. **화면 날짜가 11/18 로 멈춰 있어 신선도가 낮아요.** |

## Instagram 릴스 인기 음원 (chart `ig_reels` · 12/8 저녁 총괄 지시 · 월요일 음원 차트 제3자 회차에 같이 읽음)
- 한 줄 요약: metricool `/trending-instagram-songs/`(주간 10곡 · `h3` '#순위. 곡 – 가수' · 곡 링크 = IG 음원 페이지) + 보조 socialpilot `/blog/instagram-reels-trends`(이번 주 12곡 · Stage Peak/Rising · 'Post count' 릴스 수) · later `/blog/instagram-reels-trends`(그달 'Trend: … — 날짜' 중 이번 달 것만 · 'Audio:' 줄)을 읽어 `market_ext/music_charts_날짜.json` 의 charts 에 `{chart:"ig_reels", platform:"instagram", source, source_name, url, published, stale, rows:[{rank,title,artist,note,url,(reels · reels_text · stage)}]}` 로 넣어요. 게시 날짜(`article:published_time`)가 14일 넘은 판은 `stale:true`. 로그인 없음 · 약 3분.

## 정기 읽기 제안(총괄 판단용)
- 붙일 만한 곳은 **soundcharts 세계 20**(표지 · 곡 주소 · 조회수가 다 있음)과 **tokchart 세계 · 미국 · 영국 · 브라질 각 10**(하루 영상 수 · 7일 성장)이에요. 한 회차에 약 6분이 걸려요.
- Instagram 은 **metricool 10**(매주 새 글)이 가장 쓸 만해요. CreatorDB 는 날짜가 갱신될 때만 써요.
- 공식 차트(TikTok CC · Billboard · Shazam)는 지금 길로는 막혀 있어요.
  - TikTok CC 는 사용자가 내장 브라우저에서 TikTok One 에 로그인해 두면 다시 시험할 수 있어요.
  - Shazam 은 Apple Music 의 Shazam 차트 재생목록이 대안일 수 있어요(아직 시험 안 함).

- **줄마다 `at`(2026-12-08 총괄 지시):** 모든 줄에 읽은 시각 `at` 을 분까지 `+09:00` 로 남겨요(예: `2026-12-08T20:00+09:00`). 보이는 조회 · 재생수는 글자(`views_text`) 그대로 + 숫자(`views` · 만=1만 · 천=1천 · 억=1억 · K/M/B)로 같이 적어요. `<10K` 처럼 범위만 보이면 `views` 는 null.
