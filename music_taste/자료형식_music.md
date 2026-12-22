# 🎵 음악 취향 추천 자료 형식 (`music_taste/out/recs.json` → 보기 사본 `data/music.enc`)

> 만든 곳: **음악 취향 추천** 세션(`music_taste/recommend.py`) · 2026-12-08 · 비용 0(맥 `claude -p` 구독 + iTunes Search API 무료 · Apify · YouTube API 안 씀)
> 바꿀 때는 이 문서를 먼저 고치고 대시보드 · 계정 추적 세션에 한 줄 알려요.

## 흐름
1. 씨앗(우리 취향 곡 · 팀 자료 · 맥 밖 평문 X): **핵심 씨앗 = 계정 추적 `account_tracker/data/taste_audio.json`(★★ 취향 영상에 쓰인 음원 · 매일 따로 물음 · 점수 +6 · 생기면 저절로)** + 루트 `팀_레퍼런스곡_2026-12-07.json`(292곡 · 재생목록 10개 + IG 저장 '사운드') + `music_taste/seeds_extra.json`(TikTok 즐겨찾기 음원) + (있으면) `account_tracker/data/tt_saved_music.json` + 비서가 읽는 인스타 새 저장 `인스타_내저장_갱신/*.json` 의 `audio`(원본 오디오 빼고 · '가수 · 곡') + 👍 받은 곡.
2. 분위기(creepy · indie · phonk · jpop · meme)별로 씨앗 24곡씩 묶어 `claude -p` 에 '비슷한 곡'을 물음 → 하루 3묶음씩 돌아가며(처음엔 전부).
3. 지금 유행(`data/market/music_charts.json` · 최신 `data/market/ytcharts_*.json` · `data/trends.db` TikTok 음원 21일) 중 우리 취향에 맞는 곡도 골라 넣음.
4. iTunes Search API 로 실제 곡 확인 · 표지 · 30초 미리듣기 · 링크(3.2초 간격 · 결과는 `cache/itunes.json` 에 저장).
5. 씨앗에 이미 있는 곡은 뺌. 점수 매겨 위 150곡을 `out/recs.json` 에 씀. 실패해도 지난 결과는 지우지 않음.
6. 계정 추적 세션이 `out/recs.json` 을 공통 비밀번호로 암호화(AES-GCM · 보기 사본과 같은 방식)해 `ghs-tracker.pages.dev/data/music.enc` 로 올림 → 대시보드 `music/` 화면이 풀어서 보여 줌.

## recs.json
```json
{
 "version": 1,
 "updated": "2026-12-08",
 "generated_at": "2026-12-08T19:30:00+09:00",
 "seeds": {"count": 285, "by_mood": {"creepy": 74, "indie": 124, "phonk": 40, "jpop": 37, "meme": 10}},
 "moods": {"creepy": "공포·기괴(올디스 반전 포함)", "indie": "감성 인디·발라드", "phonk": "펑크·폰크·비트", "jpop": "보컬로이드·J-pop·게임/애니 OST", "meme": "힙합·밈 사운드"},
 "counts": {"items": 150, "trend_x_taste": 12, "verified": 148},
 "feedback_hint": "…",
 "items": [ {곡}, … ],   // 점수 높은 순 · 같은 제목(버전만 다른 곡) · 같은 가수는 1곡만
 "chart_info": {"<id>": {정보 칸 + version · check · trust · taste · use · mood}, …},   // ① 인기 음원 정보(music_charts.json 줄 id 와 같은 키 · 차트마다 위 20)
 "diversity": {"mood_share_all": {"indie": 0.38, …}, "mood_share_top30": {…}, "top30_repeat": 0.8,   // 어제 위 30곡과 겹친 몫
               "new_today": 12, "new_artist": 90, "lanes": {"kr": 5, …}, "use_filled": 140}
}
```

### 곡(items[])
| 칸 | 뜻 |
|---|---|
| `id` | 곡 키 = sha1(정규화 제목 + " - " + 정규화 가수) 앞 12자. 👍/👎 도 이 키로 받아요. 날이 바뀌어도 같은 곡이면 같아요. |
| `title` · `artist` | iTunes 공식 표기(확인 못 한 유행 곡은 차트 표기) |
| `cover` | 표지(iTunes 600×600 · 없으면 차트 표지 · null 가능) |
| `preview` | 30초 미리듣기 m4a(iTunes · null 가능). 화면에서는 누를 때만 재생 · 자동 재생 X |
| `itunes_url` | 애플 뮤직 곡 주소(null 가능) |
| `yt_search` | `https://www.youtube.com/results?search_query=가수 제목` (API 안 부름 · 검색 주소만) |
| `because` | 닮은 씨앗 곡 1~3개 `[{"title","artist","core"?}]` — **팀 자료**(암호화 사본 안에서만) · `core: true` = 계정 추적 ★★ 취향 영상에 쓰인 곡(가장 무게 큰 씨앗 · 점수 +6) |
| `why` | 왜 닮았는지 한국어 한 줄 |
| `use` | 2차창작 애니메이션 쇼츠에서 쓰는 법 한국어 한 줄 |
| `mood` | creepy · indie · phonk · jpop · meme · null |
| `score` | 0~100 = 닮은 정도(claude 1~5 × 14) + 닮은 씨앗 수(× 3 · 최대 9) + 유행이면 +10 + 씨앗에 없는 새 가수 +3 + 👍 +15 |
| `trending` | 지금 유행과 겹친 곳 `[{"platform","chart","country","rank","source"(출처 이름),"grade":"공식"|"공식 협업"|"제3자"}]` · 공식이 앞 · 모르는 출처는 제3자 · 없으면 `[]` |
| `trend_x_taste` | `trending` 이 있으면 true → 화면 '유행 × 취향' 표시 |
| `new_artist` | 씨앗 가수 목록에 없는 가수면 true(음원 다양성) |
| `verified` | iTunes 에서 실제 곡을 찾았으면 true |
| `check` | 어디서 실제로 있는 곡임을 확인했나: `"itunes"` · `"musicbrainz"`(iTunes 에 없는 옛 곡 · 유튜브에만 있는 곡) · `"chart"`(유행 차트에 실제로 나옴) · null |
| `trust` | 화면 표시용 `"확인됨"`(check 가 있음) · `"추정"`(없음 · 지금은 결과에 안 넣지만 자리만) |
| `version` | `original` · `slowed` · `sped_up` · `remix` · `cover` · `live` · `instrumental` · `edit`(제목으로 판단) |
| `country` | (12/14 새 칸) 가수가 주로 활동하는 나라 `US` · `JP` · `BR` · `ID` · `KR` · `OTHER` · 모르면 null — 화면에 쓰면 나라 칩(없으면 안 보이면 됨) · diversity 에 `country_all` · `country_top30` 숫자 |
| `lane` | 씨앗 밖으로 넓히려고 따로 물은 길이면 `us` · `jp` · `br` · `id`(12/14 새 나라 칸 · 미국 · 일본 · 브라질 · 인도네시아 가수) · `kr`(한국 인디 · OST) · `anime` · `game` · `meme`(밈 원곡) · `oldies` · `genre`(씨앗에 없는 장르) · 아니면 null → 화면 '새 영역' 칩 |
| `info` | **음악 정보 칸**(아래) |
| `genre` · `year` | iTunes 장르 · 발매 연도(null 가능) |
| `first_seen` | 처음 추천된 날(화면 'NEW' 표시용 · 오늘이면 새 곡) |
| `feedback` | 지금 받은 반응 `"up"` · null (👎 곡은 결과에서 빠져서 안 나옴) |

### ① 인기 음원 취향 칸(`chart_info[id]`)
- `taste`: 우리 취향과 맞는 정도 0~5(claude 가 씨앗과 비교 · 0 = 안 맞음 · null = 아직 안 봄) → ① '★ 취향' 칩 · '2차창작 어울림' 거르기 · 정렬
- `use`: 2차창작 쓰임 한 줄(맞는 곡만) · `mood`: 분위기

### 음악 정보 칸(`info` · `chart_info[id]`) — 대시보드 창 '정보 칸 A안'과 같은 칸 이름
```json
{"summary": "1930년대 영국 크루너 알 보울리의 대표 발라드",   // 한 줄 요약(30자 안팎 · 화면 첫 줄 굵게)
 "summary_est": false,       // true 면 출처 글 없이 만든 요약 → 요약 옆 '추정' 칩
 "facts": [{"label": "가수", "value": "Al Bowlly", "source": "Apple Music", "url": "https://music.apple.com/…"},
           {"label": "처음 발매", "value": "1934", "source": "MusicBrainz", "url": "https://musicbrainz.org/recording/…"},
           {"label": "이 음원 발매", "value": "2013", …}, {"label": "앨범", …}, {"label": "장르", …}, {"label": "길이", "value": "3:29", …},
           {"label": "버전", "value": "느리게(slowed) · 원곡은 따로 있어요", "source": "제목", "url": null},
           {"label": "유행한 곳", "value": "YouTube Shorts 노래 US 12위", "source": "우리 대시보드", "url": null},
           {"label": "2차창작 쓰임", "value": "…", "source": "AI 추정", "url": null}],
 "sources": [{"name": "Apple Music", "url": "…"}, {"name": "MusicBrainz", "url": "…"}, {"name": "Wikipedia", "url": "…"}],
 "made_at": "2026-12-08"}
```
- 사실(facts)은 무료 공개 자료에서만: iTunes lookup(앨범 · 길이 · 발매 · 장르) · MusicBrainz(처음 발매 · 길이 · 있는지 확인 · 1초 간격) · 위키백과 요약(곡 문서 → 가수 문서 · 한/일/영 · 음악 문서만). 모르는 칸은 아예 빠져요(지어내지 않음).
- 요약은 맥 `claude -p` 가 받은 사실 · 위키 글만 보고 써요. 칸이 없는 label 은 안 나와요 · source "AI 추정" 은 화면에서 흐리게 · "우리 대시보드" 는 출처 칩 없이.
- 한 번 만든 정보는 `cache/info.json` 에 두고 30일 뒤 다시 만들어요. 새 곡은 매일 실행 때(② 최대 220곡 · ① 최대 150곡) 채워요.

## 👍/👎 반응 받기(자리만 마련 · 화면은 나중에)
- 받는 파일: `music_taste/feedback.json`(맥 안)
```json
{"version": 1, "items": {"<id>": {"v": "up", "at": "2026-12-09T10:00:00+09:00"}, "<id>": {"v": "down", "at": "…"}}}
```
- 빈 파일은 이미 있어요(`items: {}`). 👍 = 점수 +15 · 다음 실행부터 씨앗으로 들어가 비슷한 곡이 더 나와요(그 곡 자신은 결과에 남음). 👎 = 결과에서 빠짐(모음에는 남아 되돌리기 가능 · `v` 를 지우면 다시 나옴).
- 화면에서 누르면 → 계정 추적 맥 서버(로그인된 요청만) 같은 길로 이 파일에 적어 주는 방식을 제안해요(화면 · 서버 세션과 정할 일).

## TikTok 저장 · 좋아요 음원 받는 곳(계정 추적 세션에 부탁)
- `account_tracker/data/tt_saved_music.json` (맥 안 · 밖에 안 올림)
```json
{"songs": [{"title": "곡 이름", "artist": "가수(모르면 빈칸)", "source": "tiktok_saved"|"tiktok_liked", "mood": null}]}
```
- '오리지널 사운드'(직접 만든 소리)는 빼 주세요. 있으면 다음 실행 때 저절로 씨앗에 들어가요.

## 하루 실행
- launchd `com.ghs.music-taste` → `ops_check/catchup.py --name music-taste --slots 11:20`(총괄 확정 12/8) → `music_taste/recommend.py`(하루 3묶음 · claude 약 4~5번 · 몇 분).
- 기록: `music_taste/logs/run.log` · 따라잡기 기록 `~/Library/Application Support/ghs-catchup/music-taste.*`


## 놓친 인기곡 `missed_top` (12/14 새 칸 · 키워드 제안 C)
`recs.json` 맨 위 칸 `missed_top` — 바깥 차트(kworb · Apple · soundcharts 등) **여러 곳에 있는데 우리 음원 목록에 없던 곡**(키워드가 만드는 `data/market/recall_music.json` 의 `missed_top` 을 받아 iTunes 조회 · 곡 정보 칸까지 같은 길로 처리). 최대 20줄 · 숫자 칸 이름은 그대로 쓰면 돼요.

| 칸 | 뜻 |
|---|---|
| `id` · `title` · `artist` | 곡(id 는 다른 곳과 같은 규칙 `rec_id`) |
| `charts` · `best_rank` | 바깥 차트 몇 곳에 있는지 · 그중 최고 순위 |
| `cover` · `preview` · `itunes_url` | iTunes 에서 찾은 표지 · 미리듣기 · 링크(없으면 null) |
| `taste` · `mood` | 우리 취향 판정(0=안 맞음 · 1~5=맞음 · null=아직 안 물음) · 분위기 |
| `source` | 화면에 그대로 쓸 출처 글자(예 '바깥 차트 12곳 · 최고 1위(kworb · Apple · soundcharts 등 집계)') · 등급은 모두 제3자 |
| `has_info` | `chart_info[id]` 에 곡 정보 칸이 있으면 true(누르면 정보 창) |

화면 제안(대시보드): 🎵 ① 인기 음원 맨 아래(또는 ③ 위)에 '놓친 인기곡' 줄 카드 — 한 줄 설명 '바깥 차트 여러 곳에서 뜨는데 우리 목록에 없던 곡'. 취향(`taste`≥3)이면 ✦ 표시.


## 씨앗에 재생목록 더함 (12/15)
계정 추적 `account_tracker/data/taste_playlists.json`(팀 YouTube 재생목록 · 맥 안 · `songs[]` = video_id · title · channel · playlist · kind)을 씨앗으로 읽어요. 제목 → 곡 · 가수는 claude 로 한 번 풀어 `cache/playlist_parse.json` 에 기억. 레퍼런스와 같은 곡이면 합치고(`in_playlist` 표시) 새 곡만 씨앗에 더해요. `recs.json` 의 `seeds.count` 가 그만큼 늘어요(화면 '씨앗 N곡' 숫자). 화면 일 없음.


## 곡마다 YouTube 영상 · 조회수 (12/15 밤 · `yt_video.py`)
추천 150곡(`items`)과 `missed_top` 줄의 `vids` **맨 앞**에 YouTube 영상 1개를 넣어요(칸 모양은 키워드 `vids` 와 같음 · 다른 곳 영상은 뒤에 최대 3개까지).
`{platform:"youtube", kind:"mv"|"lyric"|"topic"|"other", official:true|false, title, url:"https://www.youtube.com/watch?v=…", video_id, views(조회수), account(채널), duration_s, thumb(https://i.ytimg.com/vi/…/hqdefault.jpg), primary:true}`
- 고르는 차례: 공식 뮤직비디오(mv) → 가사 · 오디오 영상(lyric) → 'Topic' 채널 영상(topic) → 그 밖에 제목 · 가수가 맞는 영상(other · official:false). 커버 · 리믹스 · 라이브 · slowed 등은 곡 자체가 그 판이 아니면 뺌 · 길이가 크게 다르면 뺌. 못 찾으면 영상 칸 없음(틀린 영상은 안 넣음).
- 찾는 길: yt-dlp ytsearch(영상 정보만) · YouTube API 0 · 비용 0 · 요청 사이 5~8초 · 10곡마다 30초 쉼 · 연달아 3번 실패하면 5분 쉼. 캐시 `cache/yt_video.json`(곡 id → 결과 · 못 찾음은 7일 뒤 다시).
- 정기 실행(11:20) 끝에 캐시를 적용하고 새로 들어온 곡만 이어서 찾아요(`--no-yt` 로 건너뜀). 퍼가기가 막힌 영상일 수 있어, 화면은 안 틀어지면 `url` 링크로 열어 주세요.
- 같은 날 '버전: 원곡' 처럼 값 없는 카드는 만들지 않아요(`info.facts` 에 버전 칸은 원곡이 아닐 때만).

- **올린 날 `published`(12/15 밤):** `vids[0]`(YouTube)에 `published: "YYYY-MM-DD"`(yt-dlp 업로드 날짜 · 영상 한 개씩 정보만 읽음 · 키워드 `published` 와 같은 이름). 아직 못 읽은 영상은 칸이 없어요(null 처럼 비워 두고 화면은 조회수만).

## 🏠 학습 칸에 넣은 곡 (출처 `learn_ref` · 2026-12-16)
- 읽는 파일: `account_tracker/data/music_refs.json`(계정 추적이 만듦 · 맥 전용 · 외부 업로드 금지) = `[{title, artist, url, platform, video_id, added_at}]`. 파일이 없으면 예전 그대로. `artist` 가 비면 재생목록과 같은 방법으로 곡 · 가수를 풀어요.
- 새로 들어온 곡은 다음 회차(11:20)에 6곡씩 따로 묶어 **맨 먼저** 물어요(한 회차 최대 4묶음). 답을 받은 곡은 `cache/state.json` 의 `learn_asked` 에 적고, 그 뒤에는 다른 묶음처럼 돌아가며 물어요.
- 이 곡과 닮은 추천은 `because[].learn = true` · 점수 +20(가장 큰 가산) · 출력 `why` 앞에 `넣어 준 「곡명」과 닮음`. 사용자가 곡을 빼면 다음 계산 때 표시 · 가산도 빠져요.
- 넣은 곡 자체는 다른 레퍼런스처럼 추천에서 빠져요.

## 유튜브 요청은 문지기를 거쳐요 (2026-12-22 · 총괄 규칙)
- `yt_video.py` 의 검색(`ytsearch5:`)과 올린 날 읽기는 모두 `ops_check/yt_gate.py` 의 `run()` 으로만 보내요(한 번에 하나 · 6~12초 간격 · 10분 20번/1시간 120번).
- 봇 확인 · 429 가 나오면 문지기가 쉬는 동안 새 요청을 안 보내고, 이 프로그램도 그 자리에서 멈춰요(캐시는 저장 · 다음 회차에 이어서). 우회(쿠키 · 접속 방식 바꾸기)는 안 해요.
- 한 번 실행에 검색은 최대 40곡(`MAX_SEARCH`). 먼저 키워드가 이미 찾은 영상(공용 캐시)을 쓰고, 그래도 없는 곡만 검색해요.
- 부르는 곳: 매일 11:20 `recommend.py` 끝(`--no-yt` 로 끌 수 있어요) · 마지막으로 돈 때 12/22 11:52.

## 영상 못 찾은 곡 다시 찾기 (2026-12-22 · 사용자 지시 '음악은 무조건 영상으로')
- 못 찾은 곡은 7일을 기다리지 않고 **다음 회차에 다른 검색어 모양**으로 다시 찾아요. 모양마다 한 번씩만(`cache/yt_video.json` 의 `tried_q`), 한 회차에 곡당 3개 모양까지(`--stuck` 이면 남은 모양을 모두). 모양 = 가수+제목 · +official · 원제 그대로 · topic · (원래 표기가 있으면) 원래 표기 · '-'·'┃' 로 나눈 조각 · 제목+MV.
- 한 번 못 찾은 곡은 `claude -p` 로 원래 표기(예: 코닥 블랙 → Kodak Black)를 한 번 물어 `alt` 에 적어 두고 가수·제목 맞추기에 같이 써요(비용 0).
- 모양을 다 해 봐도 없으면 마지막 수단: 곡 이름이 제목에 든 영상 중 가장 알맞은 것을 넣고 `loose` 에 근거를 적어요(`artist` 가수도 보임 · `official` 공식 채널 · `title_only` 곡 이름만 맞음). 그래도 없으면 `video_id` 가 비어요.
- 계정 추적 · 키워드가 이미 붙인 YouTube 줄에 `video_id` 가 없으면 주소(`v=`)에서 채워 맨 앞에 둬요(`vids.py` 도 이제 처음부터 `video_id` 를 넣어요).
