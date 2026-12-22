# 새 PC(맥)에서 처음부터 돌리는 순서

> 먼저 `docs/새_키_넣기_안내.md`로 내 키들을 만들어 두세요. 아래 순서대로 한 단계씩, 단계마다 확인하고 넘어가요.
> 원래 환경: macOS · Python 3 · Node(Cloudflare `wrangler`) · yt-dlp · ffmpeg · Claude CLI(`claude -p`) · Tailscale.

## 1. 준비물 설치
```bash
brew install python@3.12 node yt-dlp ffmpeg tailscale   # 이미 있으면 건너뛰기
pip3 install -r requirements.txt 2>/dev/null || pip3 install requests cryptography yt-dlp
```
- Tailscale 앱 로그인(사용자가 직접) → 관리 화면에서 Funnel 허용.
- Claude CLI(`claude -p`로 AI 설명을 만들던 것)는 사용자가 직접 로그인. 없으면 `keyword_rank/` 쪽 설명 생성만 멈추고 나머지는 돌아가요.

## 2. 저장소 받기와 키 넣기
```bash
git clone <저장소 주소> trend && cd trend
cp .env.example .env && chmod 600 .env     # 값 채우기(docs/새_키_넣기_안내.md)
echo main > ~/.ghs_role                    # 이 PC가 메인이면 main, 서브(보기만)이면 sub
```
- `~/.ghs_role`이 `sub`이면 `ops_check/catchup.py`가 자동 작업을 건너뛰어요(두 PC가 같은 일을 두 번 하지 않게).

## 3. 사용자 경로 바꾸기
코드와 `launchd/*.plist`에 이전 PC의 홈 경로가 들어 있어요. 새 경로로 바꿔요.
```bash
grep -rln "/Users/anhyojun" . | head           # 바꿀 파일 확인
# 예: sed -i '' 's#/Users/anhyojun#'"$HOME"'#g' <파일들>   (바꾸기 전에 목록 확인)
```
폴더 이름(`트렌드 분석`)도 plist · 스크립트 안에 들어 있어요. 이름을 그대로 쓰거나 일괄 치환해요.

## 4. 로컬에서 먼저 만들어 보기(배포 없이)
```bash
SITE_PASSWORD= ACCESS_PATH=local-test-path-0000000000 python3 build.py
python3 -m http.server 8001 --directory site
# → http://localhost:8001/local-test-path-0000000000/
```
- `SITE_PASSWORD=` 로 비워야 암호화 없이 볼 수 있어요(`.env` 값이 읽히면 암호화 빌드가 돼요).

## 5. 서버 3개 켜기(계속 켜 두는 것)
각각 launchd `KeepAlive`로 켜요. 설정 사본은 `launchd/`에 있어요.
| 이름 | 포트 | 폴더 | Funnel 바깥 주소 |
|---|---|---|---|
| 영상 다운로더 `com.ghs.ytdl-server` | 8780 | `youtube_downloader/` | 443 |
| 계정 추적 `com.ghs.account-tracker` | 8790 | `account_tracker/` | 8443 |
| 댓글 확장 `com.ghs.comment-ext` | 8792 | `tiktok_tool/` | 10000 |
```bash
cp launchd/com.ghs.ytdl-server.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.ghs.ytdl-server.plist
tailscale funnel --bg --https=443 http://127.0.0.1:8780      # 다른 포트도 같은 방식
```
- 재시작은 `launchctl kickstart -k gui/$(id -u)/com.ghs.ytdl-server`로만(프로세스 직접 kill 금지).

## 6. 자동 작업 켜기(시간표)
`launchd/`에 plist 사본이 있어요. **새로 붙일 때는 `ops_check/catchup.py`로 감싸요**(꺼졌다 켜지면 가장 최근 것 한 번만 따라잡기).
| 작업 | 시각(KST) | 하는 일 |
|---|---|---|
| `youtube-today` | 08:05 · 12:05 · 16:05 · 20:05 | YouTube '오늘' 후보 |
| `account-tracker-tiktok` | 08:40 · 14:40 · 19:40 · 23:40 | TikTok 계정 수집 |
| `account-tracker-youtube` | 08:45 | YouTube 계정 수집 |
| `account-tracker-instagram` | 08:50~22:50 2시간마다 | Instagram 계정 수집(Graph API) |
| `youtube-monthly-explain` | 10:10 | 월별 설명 |
| `trend-explain` | 11:00 · 18:30 | AI 설명 |
| `weekly-brief` | 월 09:30 | 주간 브리프 |
| `brief-hit` | 월 10:00 | 브리프 반응 |
| `dashboard-run` | 09:15 · 10:30 · 13:30 · 18:15 | 수집 + 빌드 + 배포(맥으로 도는 동안) |
| `music-taste` | 11:20 | 음악 추천 |
| `ytdlp-update` | 20:40 | yt-dlp 새 버전만 갱신 |
| `account-tracker-snapshot` | 30분마다 | 계정 추적 보기 사본 올림 |
| `market-upload` · `thumb-heal` | 30분마다 | 맥 자료 올리기 · 표지 자가 치유 |
| `status-page` | 10분마다 | 현황 화면 올림 |
| `net-watch` · `net-wifi-watchdog` | 60초 · 20초 | 인터넷 기록(선택) |
- 맥 깨우기(`ops_check/wake_setup.sh` · sudo 한 번)로 새벽에 깨어나게 하면 09시 읽기가 놓치지 않아요(선택).

## 7. 앱 예약 작업(비서) 다시 만들기
`scheduled_tasks/<이름>/SKILL.md` 각각이 **예약 작업 지시문**이에요. OpenClaw/해당 에이전트 도구의 예약 기능에 같은 이름 · 같은 시각으로 등록하세요(시각은 `docs/기능_설명.md` 9절). 브라우저 읽기는 로그인한 브라우저가 있어야 해요(로그인은 사람이).

## 8. 첫 가동 확인
```bash
python3 ops_check/check.py      # 아침 점검(읽기만)
python3 ops_check/health.py     # 건강 검진(읽기만)
python3 ops_check/menu_check.py # 공통 메뉴 6곳이 같은지
```
- ❌가 나오면 그 항목 이름으로 `grep -rn`해서 원인을 찾아요. 고장은 한꺼번에 고치지 말고 하나씩.
- 처음 수집 때 Apify 크레딧이 $1 미만이면 건너뛰어요(정상 동작).

## 9. 자주 겪는 문제
- 밖에서 주소가 안 열림 → Tailscale 앱을 **완전히 종료 후 다시 켜기**(네트워크가 바뀐 뒤 꼬일 수 있어요).
- 유튜브 "자동 접속 의심" → 우회하지 말고 문지기(`ops_check/yt_gate.py status`)가 쉬는 동안 기다려요.
- 잠금 화면 비밀번호가 안 맞음 → `SITE_PASSWORD`를 바꾼 뒤 다시 빌드 · 배포했는지 확인.
- 읽기가 막힘(로그인 · 캡차) → `market_ext/막혔을_때.md`.
