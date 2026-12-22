# TikTok 전체 기간(2024~) 보내는 법 — 비서 2 → 계정 추적

> 관리: 계정 추적 세션 · 2026-12-08 · 12/14 키 없는 창(open-alltime) 추가 · 받는 곳 `account_tracker/tt_tags.py` → `alltime.ingest_tt` → `at_videos(tiktok)` → 보기 사본 `alltime.enc`
> 해시태그 넓게 모으기(같은 받는 곳 `/api/tt_ingest`)와 **방법은 같고, 키 종류와 묶음 모양만 달라요.**

## 1. 받기 창 열기 (맥 Bash · 비서 2 가 직접) — **12/14부터 키 없이**
```bash
cd ~/Downloads/"트렌드 분석"/account_tracker && python3 -B tt_tags.py open-alltime
```
- 나오는 것: `{"open": true, "until": "HH:MM", "kind": "alltime"}` → **1시간** 열려요(12/14 총괄 승인 · 3시간 → 1시간). 모자라면 같은 명령으로 다시 열어요. **키 값이 없어요** → 키 파일을 읽거나 옮겨 적을 일이 없어요.
- 보낼 때 폼에 `key` 칸을 **빼고** `payload` 하나만 보내요(나머지는 2번 그대로).
- 키 대신 서버가 이렇게 확인해요: 이 맥 안에서 직접 온 요청(127.0.0.1 · Funnel 거친 요청 거절) · Origin `https://www.tiktok.com` · 전체 기간 묶음만 · 크기 · 하루 5,000줄.
- 창과 키는 한 번에 하나예요(창을 열면 예전 키는 무효 · 해시태그 키를 만들면 창은 닫힘).
- **다 보냈으면 1시간을 채우지 말고 바로 닫아요(12/14 · 총괄):**
```bash
cd ~/Downloads/"트렌드 분석"/account_tracker && python3 -B tt_tags.py close-alltime
```
  - `{"closed": true, …, "open_now": false}` 가 나오면 닫힌 거예요. 그다음 3번 `done-alltime`(장르 · 내보내기)을 해요. `done-alltime` 만 해도 창은 닫혀요.
  - 중간에 멈추거나(403 · 캡차 · 로그인 벽) 그날 더 못 보내게 되어도 바로 닫아요.
- 키 없는 창은 **전체 기간 받기에만** 써요. 해시태그 넓게 모으기는 예전처럼 키 방식이에요(창 방식으로 넓히는 것은 보류 · 필요하면 사용자와 정함).

### (예전 방법 · 참고) 받기 키 만들기
```bash
cd ~/Downloads/"트렌드 분석"/account_tracker && python3 -B tt_tags.py start-alltime
```
- 나오는 것: `{"key": "…", "until": "HH:MM", "kind": "alltime"}` → **3시간** 동안 써요.
- 키 값은 그 Bash 결과에서만 바로 쓰고, 채팅 · 파일 · 진행 기록 · 로그에 적지 않아요.
- 키는 **한 번에 하나**예요. 이 키를 만들면 해시태그 모으기 키는 바로 무효가 돼요. 그래서 해시태그 회차가 다 끝난 뒤에 만들어요.
- 이 키로는 `"kind":"alltime"` 묶음만 받아요. 태그 묶음을 보내면 조용히 건너뛰어요. 반대로 태그 키로는 전체 기간 묶음을 받지 않아요.

## 2. 보내기 (내장 브라우저 · www.tiktok.com 페이지에서)
- 태그 모으기 때처럼 tiktok.com 탭에서 폼을 POST 해요.
  - 주소: `http://127.0.0.1:8790/api/tt_ingest`
  - 형식: `application/x-www-form-urlencoded`
  - 칸은 두 개: `key` · `payload`(JSON 글자)
- 이 맥 안에서 온 요청만 받아요. Origin 은 `https://www.tiktok.com` 이어야 해요.
  - **TikTok 페이지는 Origin 을 비워 보내요(referrer 정책) → 그러면 403.** 보내기 전에 페이지에 `<meta name="referrer" content="origin-when-cross-origin">` 를 넣어요(12/14 비서 2 확인 · 빈 묶음 시험 '받았어요 · 0개').
  - Origin 이 빈 요청은 보안상 서버가 계속 거절해요(바꾸지 않음). 해시태그 모으기도 같은 방법이에요.
- 크기 제한:
  - 한 번 보내는 크기는 3MB 까지.
  - 묶음은 40개, 한 묶음에 영상은 500개까지.
  - **하루 5,000줄까지** 받아요(넘는 것은 버림).
- 응답은 글자 한 줄이에요(예: `받았어요 · 태그 0개 · 영상 N개`). 태그 수는 늘 0이고, 영상 수만 봐요.

### payload 모양
```json
[{"kind": "alltime", "src": "popular",
  "items": [{"id": "7351234567890123456", "author": "someone", "desc": "제목 #anime",
             "create": 1715000000, "views": 1200000, "likes": 85000, "comments": 900, "shares": 1200,
             "cover": "https://p16-sign….tiktokcdn.com/…"}]}]
```

**`src` 값**

| 값 | 뜻 |
|---|---|
| `"popular"` | 프로필 '인기' 탭 |
| `"tag"` | 애니 · 게임 태그 쪽 위 영상 |
| 그 밖 | `ingest` 로 저장돼요 |

**`items` 칸**

| 칸 | 필수 | 규칙 |
|---|---|---|
| `id` | 필수 | 숫자 8~25자리 |
| `author` | 필수 | `@` 없이 · 영문 소문자 · 숫자 · `.` · `_` · 40자까지 |
| `views` | 필수 | **정수로 바꿔서** 보내요(1.2M → 1200000 · 1.5만 → 15000) |
| `desc` | 선택 | 300자까지 잘라요. `#태그` 로 애니 · 게임 장르를 먼저 판단해요 |
| `create` | 선택 | 올린 시각(유닉스 초). 없으면 영상 번호로 계산해요 |
| `likes` · `comments` · `shares` | 선택 | 정수 |
| `cover` | 선택 | 화면의 표지 주소(`https://` · tiktokcdn 계열) |

- **2024-01-01 이전 영상은 버려요.**
- 같은 영상을 다시 보내면 숫자는 더 큰 쪽이 남아요.
- 우리 팀 계정(@ghs_korea 등)도 보내 주세요. '우리 팀'으로 표시해요.
- `cover` 는 서명 주소라 며칠 뒤 만료돼요. 그래서 보기 사본 30분 회차가 **받은 지 3일 안**에 우리 사본으로 받아 둬요.

## 3. 끝내기 (맥 Bash)
```bash
cd ~/Downloads/"트렌드 분석"/account_tracker && python3 -B tt_tags.py done-alltime
```
- 키를 지우고 장르를 판단한 뒤, `alltime_export.json` 을 다시 만들어요.
- 결과에는 `"tiktok": {…}` 모은 정도가 나와요.
- 다음 보기 사본 30분 회차 때:
  - `ghs-tracker.pages.dev` 의 `alltime.enc` 에 들어가요.
  - 표지는 `alltime_thumbs_tiktok.enc` 에 들어가요.

## 막히면
- 403 · 캡차 · 로그인 벽이 나오면 멈추고 우회하지 않아요(공통 규칙).
- 진행 기록 파일에는 '어느 계정 · 태그까지 보냈나'만 적어요. 키는 적지 않아요.
- 응답이 `받기 키가 맞지 않거나 지났어요` 면 1번부터 다시 해요(창 1시간 · 키 3시간이 지남 · 또는 다른 키가 새로 만들어짐).

## Instagram 릴스 재생수(참고 · 이미 쓰는 중)
- `market_ext/alltime_ig_reels_<날짜>.json` 을 그대로 써요.
  - 모양: `{accounts:[{username, read_at, reached_2024, stop, rows:[{shortcode, url, views, views_text, posted, cover}]}]}`
- 파일이 바뀌면 다음 보기 사본 30분 회차에 읽어요.
- 표지(`cover`)도 그 회차에 우리 사본으로 받아요(12/8 20시대부터).
