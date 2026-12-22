# 계정 추적 — YouTube 시험판 (2026-12-07)

적어 둔 YouTube 채널을 날마다 기록해서, **알고리즘이 무엇을 밀어줬는지 결과(조회수)로 거꾸로 읽고**, 관련해서 지금 뜨는 영상을 추천해요.
진짜 알고리즘은 밖에서 볼 수 없고, YouTube API 의 '관련 영상' 기능은 2023년에 없어졌어요. 그래서 추천은 대시보드 인기 영상 + 검색으로 찾아요.
(이 설명과 '태그 기록이 오래되면 트렌드 겹침 NEW 는 세지 않음' 안내는 2026-12-07 사용자 지시로 화면에서 뺐어요. 계산 · 근거 줄 · NEW 동작은 그대로예요. 대시보드 YouTube 태그의 직전 기록이 오래되면 NEW 는 세지 않고 챌린지 · 밈 단어만 봐요.)

## 쓰는 법
0. 기본 추적: **우리 팀 채널**(`channels.txt` 의 `우리팀:` 줄 · 맨 위 · 기본 선택) + Roblox 애니 · 스토리형 **쇼츠** 경쟁 채널 5곳(순록 · 응차TV · zalia_snowDuck · Respawn Animation · Buapepo). 경쟁 채널은 2026-12-07 yt-dlp 의 YouTube 검색(일반 주제어만 · 할당량 0)으로 찾아, 최근 영상 대부분이 쇼츠인 곳만 골랐어요.
1. `channels.txt` 에 채널 주소를 한 줄에 하나씩 적어요(`https://www.youtube.com/@handle` 또는 `/channel/UC…`). 공개 브랜드 · 크리에이터 채널만.
   - 구글 시트로 관리하려면 `sheet_url.txt` 에 시트 주소 한 줄('웹에 게시 → CSV' 주소가 가장 확실). 시트의 `url`/`주소` 열을 읽고, `channels.txt` 와 합쳐서 추적해요(같은 채널은 한 번). 시트를 못 읽으면 `channels.txt` 만 쓰고 화면에 알려요.
2. `수집.command` 를 더블클릭 → 수집하고 `http://localhost:8790` 이 열려요(화면 서버는 launchd 가 늘 켜 둠 · 꺼져 있을 때만 `launchctl kickstart` 로 깨움 · launchd 가 없는 맥에서만 `server.py` 를 직접 띄움).
3. 날마다 한 번 누르면 구독자 · 조회수 변화와 영상별 하루 증가가 쌓여요(자동 실행은 쓸모를 확인한 뒤 정해요).

## 추적 채널 = 팀 구독 채널 237개 (2026-12-07 · 사용자 지시로 통째로 바꿈)
- `channels.txt` 를 루트 `구독채널_후보_2026-12-07.md`(팀 유튜브 계정이 구독한 채널 · git 밖 · 외부에 안 올림)의 237개로 바꿈. 우리 팀 @GHS707x · @GHS_PP · @GHS_DD 는 `우리팀:`. 바꾸기 전 목록은 `channels.backup_2026-12-07_before_subs.txt`(빠진 채널의 모은 기록은 지우지 않고 숨김만).
- 목록 상한 `LIST_MAX` 100 → 300.
- **분류**: 최근 영상(최대 50개) 제목 · 태그에 낱말이 20% 이상 나오면 그 분류(`analyze.channel_cat` · 로블록스 → 마인크래프트 → 애니 순 · 아니면 기타). 채널별 보기 · 영감 피드 위 '분류' 칩으로 걸러 봐요(고른 분류는 브라우저에 기억).
- **할당량**: 채널 정보(channels.list)는 이미 아는 채널을 50개씩 묶어 1단위 → 하루 ≈ 채널당 2단위(playlistItems 1 + videos 1) + 5단위. 237채널이면 하루 약 480단위(첫 수집 날만 채널마다 1단위 더 ≈ 710). 자동 추천 몫(하루 300) · 검색(하루 5회 ≈ 500)은 따로 · 그대로.
- 유아 대상 채널은 직접 넣은 채널 규칙대로 막지 않고 '유아 대상 주의' 경고만.
- **TikTok · Instagram 추천 후보**(`social.py`): 추적 채널 소개글(snippet.description · 추가 단위 0)에 적힌 tiktok.com/@ · instagram.com/ 주소를 모아 자동 추천 탭에 보여 줘요. 자동으로 넣지 않고 [넣기]를 누르면 위 주소 칸으로 넣어 바로 모아요. 채널 '정보'의 링크 칸은 API 로 안 나와서 못 봐요. Instagram 은 프로페셔널 계정만.

## 화면에서 채널 · 계정 주소 넣기 (2026-12-07)
- 화면 위 칸에 주소를 넣고 [추가] — 한 번에 하나 · 로그인한 사람만 · 목록 전체 100개까지(`sources.LIST_MAX`).
- 받는 주소: YouTube `@이름` · `youtube.com/@이름` · `youtube.com/channel/UC…`, TikTok `tiktok.com/@이름`, Instagram `instagram.com/이름`, 빌리빌리 · 도우인(읽기 목록으로만 · 아래 '채널 학습 칸'). 그 밖은 쉬운 안내와 함께 거절.
- YouTube: `channels.txt` 끝에 `# 직접 추가 날짜 · 메모` 줄과 함께 저장 → 바로 학습(channels.list 확인 → 최근 영상 50개 playlistItems · videos → 분석 · 자동 추천 · 리포트 다시 계산 · 보통 4단위 · 몇 초). 화면에 '학습 중 → 완료'. search.list 안 씀. 이 몫은 quota 표에 `add:` 로 따로 세고 화면 아래에 표시(이 도구 누적에 포함). 못 찾으면 목록에서 다시 빼고, 이미 있는 채널(다른 주소)도 알려 줌.
- TikTok: 저장하고 바로 yt-dlp 로 한 번 모아요(아래 'TikTok 계정 수집' · 할당량 0 · 보통 몇 초). Instagram: 저장하고 바로 Meta 공식 API 로 한 번 모아요(아래 'Instagram 계정 수집' · 비용 0 · 몇 초). 둘 다 `read_channels()` 에서 빠져 YouTube API 는 안 써요.
- '직접 넣은 목록' 펼치기: 주소 · 메모 · 상태 · '직접 추가' 표시 · [우리 팀] 체크(`우리팀:` 붙이기/떼기) · [빼기](줄을 지움 · 모아 둔 기록은 남김). 구글 시트에서 온 줄은 시트에서 고쳐요.

## TikTok 계정 수집 (2026-12-07 · `tiktok.py` · 무료 yt-dlp)
- 대상: 목록(`channels.txt` · 구글 시트)의 `tiktok.com/@이름` 줄. 적힌 순서로 **최대 200계정**(`TT_MAX_ACCOUNTS` · 2026-12-07 팀 TikTok 팔로잉 166곳을 넣으며 20→200) · 넘는 계정은 '상한 넘음 · 수집 안 함'.
- 팀 TikTok(2026-12-07 · 총괄 지시 · 루트 `틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md`): §0 우리 팀 `@ghs_korea`(`우리팀:`) + §A 팔로잉 166곳을 `channels.txt` 의 `# TikTok` 묶음에 넣었어요. §B 58곳(좋아요 · 즐겨찾기 2번 이상 8 · 팔로워 100만 이상 50)은 자동 추천 탭 '팀 TikTok 추천 후보'에 보여 주기만 해요(`social.TEAM_TT` · [넣기]로 사용자가 고름). 분류는 YouTube 와 같은 이름(로블록스 · 마인크래프트 · 애니 · 기타)을 최근 영상 제목 · 해시태그 낱말로 정해요.
- 하루 1회(한국 날짜 기준 · 이미 오늘 모았으면 건너뜀) · 계정당 최근 영상 **15개** · 계정 사이 **5~9초** 쉼 → 167곳이면 한 번에 약 25~30분(첫 수집 22분).
- 안전장치: 오래 안 모은 계정부터 돌고, 한 번에 **최대 50분**(`RUN_MINUTES`) · **연달아 6번 실패**(`STOP_AFTER_FAILS` · TikTok 이 막는 중으로 봄)하면 멈추고 나머지는 다음 실행으로 넘겨요. 첫 수집도 이렇게 며칠에 나눠질 수 있어요.
- 명령: `yt-dlp --ignore-config --no-cookies --no-cookies-from-browser --flat-playlist --playlist-end 15 -J -- https://www.tiktok.com/@이름`. **로그인 · 쿠키 · 로봇 확인 우회 · 프록시는 쓰지 않아요.**
- 모으는 것: 제목 · 조회수 · 좋아요 · 댓글 · 공유 · 저장 · 올린 시각 · 영상 주소 · 표지(`tt_videos` · `tt_video_daily` · `tt_accounts` 표 · YouTube 표 `channels` · `videos` 는 그대로). 길이 · 팔로워 수는 이 방식에선 안 나와요(화면에 '-').
- 분석: YouTube 와 같은 계산(같은 나이 보정 · 중앙값 · 일반 범위 · 터진 영상 N배 · 시리즈 · 업로드 주기 · 영감 피드). 모두 짧은 세로 영상으로 봐요. 화면에 'TikTok' 배지와 출처 'yt-dlp · 공개 정보 · 비공식이라 멈출 수 있음'.
- **실패 까닭 나누기**(2026-12-07 · 비서2 · 사용자 지시): 잠깐 막힘(429 · 1분 쉬고 한 번만 다시 → 안 되면 다음 수집) · 비공개 계정 · 보이는 영상 0개 또는 확인 불가(yt-dlp 'secondary user ID' 오류 · 빈 목록) → 이 셋은 빨간 오류가 아니라 안내이고 연속 실패 · 사흘 알림에 세지 않아요. 비공개 · 영상 0개는 **일주일에 한 번만** 다시 봐요. 화면 위에는 계정마다 빨간 상자 대신 **한 줄 요약**("TikTok 162/167 모음 · 비공개 1 · 영상 0개 3 · 다시 시도 1", 눌러서 계정 목록). 계정 사이 쉼은 5~9초, 한 번 최대 50분.
- 막히면(오류 · 빈 결과): 기존 기록은 지우지 않고 '수집 실패 · 날짜'로 표시 → 다음 날 다시. **사흘 연속 실패**면 `logs/tiktok_alert.txt` 에 한 줄 + 화면 '문제' 목록(총괄 세션이 확인). 기록은 `logs/tiktok.log`.
- 실행: 매일 **08:40 · 14:40**(14:40 은 그날 못 한 계정만 · 다 했으면 바로 끝) launchd `com.ghs.account-tracker-tiktok` 이 `collect.py --tiktok-only` 를 돌려요(YouTube API 0단위 · 로그 `logs/tiktok.*.log`). 손으로는 `수집.command`(전체 수집 안에 TikTok 단계 포함 · 같은 날 두 번이면 건너뜀).
- 자동 추천 탭의 TikTok 후보는 보여 주기만(자동으로 넣지 않음 · 이미 모으는 계정은 '추적 중').

## Instagram 계정 수집 (2026-12-07 · `instagram.py` · Meta Graph API · 무료)
- 대상: 목록의 `instagram.com/이름` 줄. 적힌 순서로 **최대 150계정**(`IG_MAX_ACCOUNTS` · 2026-12-07 30→150) · 넘는 계정은 '상한 넘음 · 수집 안 함'.
- 방법: 공식 Meta Graph API 의 `business_discovery`(다른 프로페셔널 계정 조회)만 써요. 열쇠는 루트 `.env` 의 `IG_PAGE_TOKEN` · `IG_USER_ID`(읽기만 · git 밖). 값은 `scrub()` 으로 화면 · 로그 · 오류에서 지워요. **Apify 0 · 비용 0.**
- **프로페셔널(비즈니스 · 크리에이터) 계정만** 돼요. 개인 · 나이 제한 · 없는 이름은 '프로페셔널 계정이 아니라 못 모음'(실패로 세지 않음).
- 모으는 것: 팔로워 · 게시물 수(`ig_account_daily` · 날마다 쌓여 변화 · 추이) + 최근 게시물 25개의 좋아요 · 댓글 · 조회수 · 올린 시각 · 글(앞 500자) · 주소(`ig_media` · `ig_media_daily`). 사진 파일(`media_url`)은 안 받아요(표지는 계정 프로필 사진).
- 분석: 조회수가 나오는 릴스 · 영상만 YouTube 와 같은 계산(N배 · 같은 나이 비교 · 업로드 주기 · 영감 피드). 사진 · 묶음 게시물은 조회수가 없어 N배에서 빼고 그 수를 화면에 적어요.
- 호출 한도: 시간당 약 200회 → 하루 1회(계정당 1회 · 1초 쉼) + 화면에서 넣을 때 1회. 응답의 사용률이 80% 넘으면 나머지는 다음에.
- 막히면: 기존 기록은 지우지 않고 '수집 실패 · 날짜' → 다음 날 다시. **사흘 연속 실패**면 `logs/instagram_alert.txt` + 화면 '문제' 목록. 기록 `logs/instagram.log`.
- **열쇠 기한:** 하루 1회 `debug_token` 으로 '자료 접근 기한'(`data_access_expires_at` · 지금 2027-03-07)을 확인해 **30일 전부터** 화면 '문제'에 "Meta 앱 다시 로그인 필요"를 띄워요. Meta 개발자 화면에서 다시 로그인하면 늘어나요.
- 프로페셔널 아님으로 나온 계정은 **일주일에 한 번만** 다시 봐요(호출 아끼기).
- 실행: 매일 **08:50 · 12:50 · 16:50**(뒤 두 번은 그날 못 한 계정 · [B] 확인 남은 몫만 · 2026-12-07 첫 실행에서 실제 한도는 한 시간에 약 80회였어요) launchd `com.ghs.account-tracker-instagram` 이 `collect.py --instagram-only`(로그 `logs/instagram.*.log`). 손으로는 `수집.command`(전체 수집 안에 Instagram 단계 포함 · 같은 날 두 번이면 건너뜀).
- 팀 자료라 외부 서버에 올리지 않아요(모두 이 맥 안).

## 언제나 열리는 보기 사본 (2026-12-08 · 총괄 · 사용자 확인 · Cloudflare Pages 무료 · `https://ghs-tracker.pages.dev/`)
- 맥이 잠들어도 볼 수 있게, 화면 자료(report.json)와 주간 브리프를 **gzip → AES-256-GCM(PBKDF2-SHA256 600000회 · 공통 비밀번호)** 로 암호화해 올린 정적 사본이에요. 평문 팀 자료는 올리지 않아요(사용자 결정으로 '팀 자료 외부 서버 금지'의 이 사본만 예외 · 암호화본만).
- `snapshot.mjs`: 사본 만들기(`snapshot_site/`) · 비밀번호는 키체인에서 바로 읽고 출력하지 않음 · 끝에 점검(비밀번호 · `.env` 값 · 평문 팀 자료가 사본에 있으면 실패 → 안 올림).
- `snapshot_deploy.py`: 재료가 바뀌었을 때만 사본 만들기 → `wrangler pages deploy`(프로젝트 `ghs-tracker` · 대시보드 `ghscontents` 와 따로). wrangler 는 `snapshot_tools/` 에 **정확한 판(3.114.17 · package-lock.json)** 만 써요(열쇠를 쥔 채 새 판을 내려받지 않게 · 다시 깔기: `cd snapshot_tools && npm ci`). Cloudflare 열쇠는 루트 `.env` 에서 wrangler 환경변수로만. 실패해도 지난 사본 그대로 · 기록 `logs/snapshot.log`(정해진 한 줄만 · node/wrangler 원문은 안 남김). 옛 `snapshot_deploy.sh` 는 launchd 의 zsh 가 Downloads 를 못 읽어서 파이썬으로 바꿨어요.
- 파일 형식: `data/report.enc`(전체) · `data/report_youtube|tiktok|instagram.enc`(플랫폼별 · 대시보드 ③ 용) · `data/brief.enc` = `v1.<salt base64>.<base64(iv 12 + 암호문 + 태그 16)>`(gzip 된 JSON · PBKDF2-SHA256 600000회 · `lock.json` 에 `iter` · `built`). 대시보드(`ghscontents.pages.dev` · 옛 df3)만 CORS 로 `lock.json` · `data/*` 를 읽을 수 있어요(`_worker.js`).
- 우리 팀 위치(`teampos.py` · 12/8 · 플랫폼 탭 보완 D): report.json 의 `team_pos` → 플랫폼별 사본에 그 플랫폼 값만. 우리 팀 최근 30일 영상(YouTube 쇼츠만) 조회수 중간값 vs 우리 분야 추적 계정이 최근 30일에 올린 세로 영상 위 10 중간값 · 몇 배 · 몇 위쯤. 팀 자료라 사본 안에서만.
- 바로가기: `?view=top&plat=tiktok` · `?view=feed&plat=instagram` · `?view=brief`(view = channels · feed · top · hooks · brief / plat = youtube · tiktok · instagram).
- 언제: 수집 · 화면 다시 만들기가 끝날 때마다(`collect.py` 저장 뒤) + launchd `com.ghs.account-tracker-snapshot`(30분마다 · 맥이 깨어나면 한 번 · 주간 브리프 바뀐 것도 여기서).
- **몰림 줄이기(12/15 · 사용자 승인 · 총괄)**: ① 내용이 같은 암호 파일은 지난 암호문을 그대로 둬요(salt 를 이어 쓰고 · 비밀번호가 바뀌면 새 salt · 기록 `logs/snapshot_enc_state.json` 은 맥에만) → wrangler 가 해시가 같은 파일은 안 올려요. ② 지난 올림과 비교해 바뀐 파일이 0이면 올림 자체를 건너뜀(로그 '변경 없음 건너뜀' · 목록 `logs/snapshot_manifest.json`) · 올리면 '바뀐 파일 N개 · KB' 를 남김. ③ 올림 앞 바깥 표지 받기(`alltime.save_ext_thumbs`)는 한 장씩 · 장 사이 0.3~0.6초 · 못 받은 표지는 하루 한 번만 다시(`at_thumb_try`). ④ 3MB 넘는 그림은 크기만 보고 받지 않음(`thumbs.fetch`) · `tt_reread` 표지는 원본(약 7MB) 대신 보통 표지. wrangler 동시 올림 3은 wrangler 고정값이라 그대로(바뀐 파일이 적어 보통 한 묶음).
- **켜기 스위치 `snapshot.on`**: 이 파일이 있을 때만 올려요. 지우면 바로 멈춰요(이미 올린 사본은 남음 · 내리려면 Cloudflare 에서 프로젝트 삭제).
- 사본 화면: 같은 공통 잠금(trendLock · #sn= 넘기기) · 비밀번호가 틀리면 '맞지 않아요', 자료를 못 받으면 '못 불러왔어요', 자료가 깨졌으면 '깨졌어요'(비밀번호 탓으로 돌리지 않음) · 맨 위에 '마지막 갱신 · 실시간 화면 열기(:8443)' · 서버가 있어야 하는 것(주소 넣기 · 목록 고치기 · 자동 추천 탭)은 숨김. 없는 주소는 404.

## 뜨는 속도 · 주간 브리프 (2026-12-07 · 총괄 · 사용자 지시 · 비용 0)
- **뜨는 속도**(`speed.py` · 루트 `design_공통기준.md` '## 뜨는 속도' 그대로): 하루 증가 = (가장 최근 − 바로 전 기록) ÷ 날 수(두 기록이 20시간 이상일 때만, 아니면 "—") · 시간당 조회수 = 누적 ÷ 올린 뒤 시간(최소 1시간). 영상 줄의 '평소의 N배' 아래에 `하루 +N`, 영감 피드 · 이번 달 TOP 에 **'빨리 크는 순'** 칩(하루 증가 큰 순 · 없으면 시간당 × 24 로 비교하고 '(추정)'). Instagram 조회수가 없는 게시물은 좋아요 + 댓글.
- **주간 브리프** 탭: 루트 `weekly_brief/` 의 `latest.md` · `YYYY-MM-DD.md` 만 읽어 보여 줘요(키워드 랭킹 세션이 매주 월요일 오전에 씀). 서버 `/api/brief?name=latest|YYYY-MM-DD`(로그인 필요 · 이름은 그 두 형식만 · 폴더 바로 안 .md 만 · 512KB 까지 · 읽기만). 화면은 모든 글자를 먼저 esc 한 뒤 제목 · 목록 · 굵게 · 표 · https 링크만 꾸며요. 파일이 없으면 '첫 브리프는 12/14(월) 오전'.

## 넓게 모으기 — 추적 계정 밖 '이번 달 TOP' (2026-12-08 · 총괄 · 사용자 지시 · 비용 0)
- 화면: '이번 달 TOP' 의 TikTok · Instagram 에 **전체(해시태그에서 모음) / 추적 계정** 고르기. 그 달(한국 시각)에 올린 것만 · TikTok 은 조회수, Instagram 은 **좋아요 + 댓글** 순(Meta 가 해시태그 게시물 조회수를 안 줌) · 줄마다 어느 해시태그에서 왔는지 · 우리 팀 표시 · '우리 분야 태그만'(기본 켬 · 끄면 키워드 랭킹의 뜨는 태그 것도). 처음에는 자료가 있으면 '전체', 없으면 '추적 계정'. 자료는 최근 3달만(`wide.py`).
- 대상 태그: 씨앗 `market_ext/우리분야_해시태그.md`(비서2 · 읽기만)의 우선 1 + 키워드 랭킹(`data/keyword_rank/history.json` · 읽기만)의 뜨는 태그 5개.
- **Instagram(`ig_tags.py` · 자동)**: 공식 `ig_hashtag_search` → `top_media`(2쪽) · `recent_media`(1쪽). 태그마다 하루 한 번 · 기존 08:50 · 12:50 · 16:50 실행에 한 번에 9개씩 붙임 · 사용률 80% 넘으면 멈춤 · 큰 태그는 50→25→10개씩으로 줄여 다시. **7일 동안 서로 다른 태그 28개 안**(Meta 상한 30 · 여유 2 · 12/8 25→28 · 쓴 태그 · 날짜는 `ig_tag_use`). 차례: 씨앗 · 취향(약 21 · 이번 주 아직 안 쓴 것은 자리를 남겨 둠) → **키워드 IG 주제**(`data/keyword_rank/history.json` 마지막 instagram 목록 위 10 · 그림 있는 게시물이 아직 없는 것만 · 한 번 읽으면 빠짐 · 실행마다 먼저 · 12/8 총괄) → 키워드 TikTok 뜨는 태그. 키워드 `list_thumbs.py` 가 `ig_tag_media`(tags · thumb_file)에서 그 주제 그림을 가져가요(`thumbs_index.json` 줄 키 = 주제 줄 url). 지금 한 번: `python3 -B ig_tags.py --topics`. 표: `ig_tag` · `ig_tag_use` · `ig_tag_media`(처음 본 때 · 마지막 확인 · 좋아요/댓글 최댓값 · 태그). 계정 이름을 안 줘서 우리 팀은 이미 모은 팀 게시물 id 로 맞춤.
- **TikTok(`tt_tags.py` · `tt_collect.js` · 손으로 주 1~2번)**: 사용자가 계정 추적 세션에 **"TikTok 모아줘"** 한 줄 → Claude 가 `python3 tt_tags.py start`(받기 키 3시간 · 태그 20개) → 내장 브라우저(팀 계정 로그인)의 tiktok.com 탭에서 `tt_collect.js` 를 태그마다 실행(`/api/challenge/detail` → `/api/challenge/item_list` 30개씩 3쪽 · 요청 사이 4~8초 · 100요청 이하) → 모은 것은 대화로 옮기지 않고 그 탭에서 **폼 POST 로 `http://127.0.0.1:8790/api/tt_ingest`**(TikTok CSP 가 fetch 를 막아서 · 받는 쪽은 이 맥에서 직접 온 요청 · Origin tiktok.com · 키 · 3MB 상한만) → `python3 tt_tags.py done [막힌 까닭]`. **403 · 확인(캡차) · 로그인 요구가 한 번이라도 나오면 바로 멈추고 알림(우회 X)**. 표: `tt_tag` · `tt_tag_video` · `tt_tag_meta`.

## 이번 달 TOP (2026-12-07 · `monthly.py` · 총괄 · 사용자 지시 · 비용 0 · 호출 0)
- 탭 '이번 달 TOP': 플랫폼(YouTube · Instagram · TikTok) · 달(이번 달 · 지난달 …)을 골라 **그 달에 늘어난 조회수** 순으로 100개.
- 늘어난 조회수 = 그 달 마지막 기록 − 첫 기록(`video_daily` · `tt_video_daily` · `ig_media_daily`). 그 달에 올린 영상은 첫 기록을 0 으로 봐요. Instagram 은 조회수가 없는 게시물이면 **좋아요 + 댓글**로 대신하고 줄에 적어요.
- 거르기: '그 달 올린 영상만' · '우리 팀 빼고 보기'(우리 팀은 기본으로 '우리 팀' 표시와 함께 들어감) · 분류 칩(영감 피드와 같은 것 · 레퍼런스(장르 밖) 포함).
- 한 줄: 썸네일(없거나 깨지면 회색 칸) · 제목 · 계정 · 늘어난 값 · 누적 · 올린 날 · [댓글] · [받기].
- 보고서엔 플랫폼 · 달마다 상위 300개만 담고 화면에서 거른 뒤 100개를 보여요. 기록 시작이 2026-12-07 이라 12월 값은 얇은 게 정상(화면에 '기록 시작' 안내).

## 우리 분야 유행 · TikTok 숫자 확인 (2026-12-07 · `buzz.py` · `tiktok.py` · 비서2 · 사용자 지시 · 비용 0 · API 0)
- **우리 분야 유행**(영감 피드 맨 위 · 접기/펼치기): 추적 중인 TikTok · Instagram 계정이 최근 7일(올린 날)에 쓴 해시태그. **계정 수 → 게시물 수** 순(한 계정이 여러 번 써도 1곳) · 계정 2곳 이상만 · 흔한 태그(#fyp · #foryou · #viral · #reels · #explore 등 `buzz.GENERIC`) 뺌 · 지난주(8~14일 전) 0곳이면 '새로 뜸' · 우리 팀이 쓴 태그는 '우리 팀' 표시. 이미 모은 글만 써서 새 호출 0. 첫 주는 지난주 자료가 적어 '새로 뜸'이 많을 수 있어요.
- **TikTok 숫자 의심**: yt-dlp 숫자(조회수 · 좋아요 · 댓글)가 가장 최근 기록보다 줄었거나 0이면 그날 값은 `tt_video_daily` 에 덮지 않고 `tt_suspect`(이전 값 · 날짜 · 새 값)에 따로 남겨요. 화면 '우리 분야 유행' 설명 줄과 `logs/tiktok.log` 에 '오늘 의심 n개'.
- **공식 확인(oEmbed)**: 의심 영상 · 새 영상(처음 본 · 7일 안)만 `tt_check` 줄에 넣고, 수집 끝에 최대 60개 · 1.5초 간격으로 `https://www.tiktok.com/oembed?url=` 확인. **2026-12-07 시험: 지금 TikTok oEmbed 는 작성자 · 제목 없이 iframe 만 주고 없는 영상 번호에도 같은 답** → 확인할 수 없어서 그날은 1번만 부르고 멈추고 '확인 불가'로 남겨요(나중에 TikTok 이 작성자를 다시 주면 자동으로 확인해요).

## 인스타 저장 레퍼런스 묶음 (2026-12-07 · `ig_ref.py` · 총괄 · 비서1 지시 · 사용자 승인)
- 재료: 루트 `인스타_저장목록_추적나눔_2026-12-07.txt`(git 밖 · 공개 금지 · 1,040줄). 표 `ig_ref`.
- **[A] 91곳 바로 추적**: 우리 팀 `ghs.contents2026`(`우리팀:`) + 2번 이상 저장 75곳 + 애니 · 툰 15곳 → `channels.txt` 의 `# Instagram 레퍼런스(장르 밖) · 인스타 저장 [A]` 묶음.
- **[B] 302곳**([영감] · [그림] 한 번 저장): `business_discovery`(username · followers_count 만)로 프로페셔널 여부 · 팔로워를 **하루 100곳 안쪽**(`CHECK_DAILY`) 확인 · 2초 쉼 · 사용률 80% 넘으면 멈춤 → 08:50 · 12:50 · 16:50 정기 수집 뒤 남은 몫(그날 계정 수집이 먼저). 다 확인되면 **한 번만** 팔로워 큰 순으로 A 와 합쳐 **150곳**(`TRACK_MAX`)까지 `[B+]` 묶음으로 넣어요.
- **[C] 647곳 + 남은 [B]**: 자동 추천 탭 'Instagram 추천 후보'에 보여 주기만(저장 많은 순 · [넣기]로 고름 · 자동 추가 없음).
- 이 묶음은 분류 **'레퍼런스(장르 밖)'**(`ref`)로 따로 보여요 → 로블록스 · 애니 분류와 섞이지 않고, 자동 추천(YouTube 만)에도 안 쓰여요. 우리 팀 계정은 우리 팀 표시 그대로.
- 프로페셔널이 아닌 계정(개인)은 지우지 않고 '프로페셔널 아님 · 못 모음'으로만 둬요.

## 사이트 묶음 통합 · 잠금 (2026-12-07)
- 밖에서: `https://macbook-pro.tail7096fd.ts.net:8443/` (Tailscale Funnel → 127.0.0.1:8790 · Funnel 과 launchd 등록은 총괄 세션이 관리). 팀 채널 자료가 있어서 Cloudflare 같은 외부 서버에는 올리지 않아요.
- 화면 서버 운영(2026-12-07~): launchd `com.ghs.account-tracker` 가 `/opt/homebrew/bin/python3 -B server.py` 를 맥 켤 때 시작 · 멈추면 30초 뒤 다시 켬 · 로그 `logs/server.*.log`. **서버를 직접 kill 하거나 따로 띄우지 않아요.** 코드를 고쳐서 다시 켜야 하면:
  `launchctl kickstart -k gui/$(id -u)/com.ghs.account-tracker`
- 맨 위에 사이트 묶음 공통 메뉴(루트 `sitenav_공통메뉴.html` 그대로 · 👤 계정 추적에 on) + 공통 잠금 화면(trendLock).
- 잠금(`server.py` · `youtube_downloader/server.py` 방식): 키체인 공통 비밀번호(계정 keyword-rank · 서비스 trend-keyword-rank · 못 읽으면 `ACCOUNT_TRACKER_PASSWORD` · 둘 다 없으면 아무것도 안 열림). 로그인 없이 열리는 건 자료 없는 `index.html` 뿐이에요(서버가 그 파일 하나만 직접 보냄 · 요청 경로로 파일을 찾지 않음). `report.json` · `/api/*` 는 401. 경로에 `%` · `;` · `..` · `//` 같은 글자가 있으면 404(2026-12-07 보안 점검 반영). 로그인 쿠키 `atrk`(HttpOnly · SameSite=Strict · https 면 Secure · 서버를 다시 켜면 새로 · 화면은 저장된 비밀번호로 저절로 다시 로그인). `/login` 시도 제한: 주소별 10분 5번 → 15분(동시에 몰려도 한 번에 하나씩 셈 · 표 크기 상한 5,000). 전체는 막지 않고 틀릴 때마다 1초(10분 30번 넘으면 2초) 늦게만 답해요 — 누가 일부러 모두를 잠그지 못하게. 이미 로그인된 브라우저는 통과. 요청 크기는 0~4,000바이트만(음수 거절). Funnel 뒤는 X-Forwarded-For 마지막 값. Host · Origin 은 localhost · 127.0.0.1 · `macbook-pro.tail7096fd.ts.net`(:8443 또는 포트 없음)만. localhost 에서도 같은 잠금.

## 자동 추천 채널 (2026-12-07 · `discover.py` · `server.py`)
- **무엇을 읽나(읽기만)**: 대시보드 저장소 최신본(`git fetch` 30분에 한 번 · 대시보드의 `origin/main` 은 건드리지 않게 따로 받은 참조 `refs/account-tracker/main` 에서 `cache/` 로 복사)의 `data/trends.db`(YouTube 인기 영상 · 쇼츠 순위 · TikTok 인기 영상 · 최근 14일), `data/explain.json`(키워드 랭킹 설명 영상), `data/keyword_rank/history.json`(유행 IP 해시태그 크리에이터), `data/roblox_trend.json`(Roblox 게임 칸 · 우리 추적 영상 제외), `data/crosscheck/*.json`(IP · 밈 이름), `rules/roblox_games.json` + 월별 인기 영상 `youtube_monthly/cache/`(이번 달 · 지난달 · 나라별 + 애니). 키워드 랭킹 `site/data.json` 은 암호화돼 있어 안 읽고 원본 `history.json` 을 읽어요.
- **점수**: 3×나온 탭 수(같은 사이트 탭은 1) + 1.5×나라 수(최대 5) + 0.5×날 수(최대 7) + 0.4×영상 수(최대 10) + 주제 가산(Roblox 12 · 게임 사전 이름 +3 · 애니/스토리 6 · 게임 애니 +4 · 스토리형 쇼츠 +3 · IP/밈 1.5 · 쇼츠 위주 1).
- **출처 균형**(총괄 2026-12-07): 채널마다 출처 하나(Roblox 주제 > 쇼츠 순위 > 대시보드 인기 > 키워드 > 유행 IP · 밈 이름 > 월별 순으로 먼저 맞는 것). 한 출처는 **12개(40%)까지**만 넣고 나머지는 다른 출처에서 점수 순으로 채움(모자라면 빈자리). 고정한 채널은 빼지 않음. 화면에 출처별 개수 한 줄. 두 번 이상 나온 채널만. 채널마다 "왜 추가됐나" 한 줄(탭 · 나라 · 대표 영상 · 주제/키워드/IP).
- **목록**: 최대 30개(`AUTO_MAX`). 넘치면 점수 낮은 것부터 교체(1점 이상 높을 때만 · 고정은 그대로). '빼기'한 채널은 다시 안 넣음. 우리 팀 · 직접 넣은 채널은 제외(직접 넣으면 그쪽이 우선). 채널 목록에는 '자동 추천' 칸으로 나눠 보여요. 자동 추천 채널은 검색 추천(search.list) · 훅 자막(하루 10개) 대상에서 빠져요.
- **좁히기**(사용자 지시 2026-12-07): 주제가 맞는 채널만 넣어요 — Roblox(게임 사전 이름 포함) · 게임 애니 · 스토리형 애니 쇼츠(`TOPICAL`). 주제가 없으면 인기만 높아도 안 넣고, 맞는 채널이 30곳보다 적으면 빈자리. 월별 인기 '애니' 칸에서 온 채널은 애니로 봐요. 두 번 이상 나와야 하는 규칙은 그대로인데 **Roblox 주제는 한 번만 나와도 후보**(Roblox 게임 칸이 비어 있을 때가 많아서). 이미 목록에 있던 주제 밖 채널은 '주제 밖'으로 빠짐(고정은 그대로).
- **기피(유아 만화)**: 유아 · 어린이 대상 채널은 `auto_recs.state='kids'` 로 따로 두고 자동 추천에 넣지 않아요(고정이어도 뺌). 판별 순서 ① YouTube 채널 `status.madeForKids` ② 영상 `status.madeForKids`(알려진 영상 절반 이상) ③ 채널 이름 낱말 ④ 영상 제목 · 태그 낱말(2개 이상 · 30% 이상, YouTube 가 '아동용 아님'으로 알려 준 채널은 5개 이상 · 60% 이상 — Roblox 롤플레이의 baby · toddler 오탐 방지). 낱말: `KIDS_RE`(kids · nursery · baby · toddler · cocomelon · peppa · 동요 · 유아 · 어린이 · 童謡 · cartoon for kids · learning colors 등). madeForKids 는 이미 부르는 channels · videos 호출에 `status` 만 더해 받아요(단위 그대로 · `chan_flags` · `vid_channel.mfk`). 화면 자동 추천 탭 아래 '기피 채널(유아 만화)' 목록 + 까닭 한 줄 + [기피 풀기](`/api/auto/unkids` · `kids_ok=1` → 다시 판정 안 함). 다시 계산해서 까닭이 사라지면 저절로 풀려요. **직접 넣은 채널은 막지 않고** 채널 목록 · 상세에 '유아 대상 주의' 경고만.
- **언제**: 페이지를 열 때마다 `/api/auto` 가 다시 계산(비용 0). 새로 들어온 채널 · 오늘 아직 안 모은 채널이 있으면 뒤에서 수집하고 `report.json` 을 다시 만들어 화면이 저절로 바뀌어요. `수집.command` 도 같은 일을 해요.
- **비용**: channels · playlistItems · videos(채널 하나 3단위) + 이름만 아는 후보의 채널 확인(videos 50개당 1)만. **자동 추천 몫 하루 300단위 상한**(`AUTO_DAILY_UNITS` · quota 표에 `auto:` 로 따로 셈 · 화면 표시). search.list 는 안 써요. 30개면 하루 약 90단위.
- **TikTok · Instagram**: 대시보드 TikTok 인기 영상 · 유행 IP 크리에이터의 작성자를 '후보'로만 보여 줘요(자동으로 넣지 않음 · 모으려면 화면 위 칸에 주소를 넣으면 yt-dlp 로 수집 · Apify 추가 사용 X). Instagram 은 자료에 작성자가 없어 후보 없음.

## 화면 (위의 칩 네 개: 채널별 보기 · 영감 피드 · 훅 분석 · 자동 추천)
- **진단(구체적 비교)**: 숫자 되풀이 대신 같은 채널 안의 묶음끼리 '몇 배' 비교 — 시리즈 · 반복 이름 · 쇼츠 길이(20초 미만 / 20~40초 / 40초 이상) · 첫 5초(잘 된 vs 보통 각 3개 이상일 때) · 제목 첫머리. 근거가 충분한 것 먼저, 최대 5줄.
- **기준값**: 중앙값(평균 아님) + 일반 범위(가운데 50% · 25~75%) + **급상승 제외**(Q3 + 1.5×(Q3−Q1) 위 · 표본의 10%까지). 영상마다 '범위 안 · 위 · 아래 · 급상승' 표시, 개수 요약. 쇼츠가 5개 이상이면 쇼츠 기준값을 대표로.
- **시리즈 · 반복 이름**: 제목 꼬리표(' - 99 NIGHT IN THE FOREST | …', '[Animal Hospital]', 끝 괄호) · 반복 이름(제목의 대문자 이름 · 이름 같은 태그) 으로 묶고, 묶음 중앙값 N배 vs 나머지. 거의 모든 영상에 붙는 꼬리표(예: 'ROBLOX ANIMATION')는 채널 공통이라 뺌. 3개 이상만.
- **쇼츠 중심**: 쇼츠가 10개 이상이고 절반 넘으면 '잘 된 까닭'은 쇼츠끼리만 비교. 영감 피드는 처음에 쇼츠 · 최근 30일만.
- **근거 줄**: 모든 결론 아래 `기간 · n · 기준 · 출처`. n 이 10 미만이면 회색 '근거 부족'.
- **영감 피드**(2026-12-07 사용자 지시로 바꿈): 추적 채널 전체의 모은 영상(채널별 `videos`)에서 고른 **기간(7일/30일/전체) · 형식 · 채널 묶음(우리 팀/경쟁/자동 추천) 안의 영상을 단순 조회수가 높은 순으로 상위 100개**. 기본 정렬 조회수순(최신순은 그 100개를 날짜로만 다시 줄 세움 · 배수순은 뺌). '왜 골랐나'는 "최근 30일 쇼츠 중 조회수 3위" 식. '평소의 N배'는 고르기 · 정렬에 안 쓰고 작은 참고 글자로만. 까닭: 배수 기준은 조회수가 낮던 채널의 한 번 튄 영상이 위로 뻥튀기됐음(예: 39만 회가 15배로 1위).
- **같은 나이 비교**: 날마다 잰 조회수(시각까지 저장)로 '1 · 3 · 7일째 조회수'끼리 같은 형식 본인 중앙값과 비교. 앞뒤 기록이 3일 안이면 이어서 추정, 아니면 그 나이 ±0.5 · 1 · 1.5일 안의 기록을 씀. 같은 형식·같은 나이 기록이 3개 모이기 전에는 '기록 쌓는 중'.
- **훅 분석**: 잘 된 영상(채널마다 조회수 상위 20%)의 자막 첫 5초만 yt-dlp 로 받아(`hooks.py` · 영상 파일 X · 로그인/쿠키 X · 할당량 0) 시작 방식을 규칙으로 분류(말 없이 시작 · 질문 · 숫자/돈 · 보는 사람 부르기 · 1인칭 · 도전/내기). **하루 10개**(`HOOKS_DAILY_MAX`): 우리 팀 잘 된 영상 → 우리 팀 '범위 안' 보통 영상 3개(비교용) → 경쟁 채널은 돌아가며 조회수 높은 것부터. 목록도 조회수순(배수는 참고). AI 요약은 안 씀.
- 추적 중인 채널: 구독자 · 전날 대비 · 업로드 주기 · 최고 조회수(최근 영상 중)
- 조회수가 높은 영상(채널별): **잘 된 영상 = 이 채널 최근 영상 중 조회수 상위 20%(최소 3개 · 하루 안 된 영상 제외 · `HIT_SHARE`)** — 2026-12-07 사용자 지시로 배수 기준에서 바꿈. '잘 된 까닭' · 훅 비교 · 시리즈의 '잘 된 수' · 검색 추천 검색어도 이 기준. 평소의 N배(참고로만 계산 · 표시) = 경과일 보정 조회수 ÷ 같은 형식 최근 영상 중앙값(급상승 제외). 형식은 쇼츠(3분 이하 + **YouTube `/shorts/` 주소 판정** · 영상마다 한 번 · 할당량 0 · 정사각형 1:1 쇼츠도 잡힘. 판정 실패 때만 세로 기준) · 짧은 영상(1분 이하 가로 · 티저 등) · 롱폼 셋. '롱폼 길이' 비교는 롱폼만. 보정은 `log(1+일수)/log(91)`(90일에 거의 다 쌓였다고 봄). 하루 안 된 영상은 점수 보류. 같은 나이 비교의 '가장 잘 된 영상'도 그 나이 조회수 최고로 고름. 진단 · 시리즈의 '평소의 몇 배' 비교(같은 채널 안 묶음끼리)는 그대로 둠.
- 잘 된 까닭: 잘 된 영상 vs 나머지 — 쇼츠 비율 · 롱폼 길이 · 제목 길이/숫자/물음표/괄호/이모지/대문자/해시태그 · 제목 첫머리(1인칭 · 질문형 · 숫자 · 괄호 등) · 태그 수 · 올린 요일·시간(한국) · 자주 나오는 태그 · 제목 단어. 차이가 큰 것만 문장으로. AI 요약은 아직 안 씀(쓰게 되면 키워드 랭킹 `explain.py` 처럼 맥의 `claude -p` 방식).
- 트렌드와 겹침: 루트 `data/trends.db`(대시보드 · **읽기만**)의 YouTube 인기 태그(5개 나라)와 겹치는 태그. 밈 표시는 대시보드 밈 후보와 같은 규칙. 채널 영상이 인기 영상 목록에 오른 적이 있으면 따로 알려요.
- 관련해서 지금 뜨는 영상: 대시보드 인기 영상 중 태그 · 제목 단어가 겹치는 것 → 3개 미만이면 하루 한 번 `search.list`(최근 7일 · 조회수 순 · 검색어 = 최근 가장 잘 된 영상 제목).

## 할당량 (루트 `.env` 의 `YOUTUBE_API_KEY` · 하루 10,000 · 다른 도구와 공유)
| 호출 | 단위 | 언제 |
|---|---|---|
| channels.list · playlistItems.list · videos.list | 채널마다 3 | 수집할 때마다 |
| 같은 호출(자동 추천 몫) | 채널마다 3 · 채널 확인 50개당 1 | 자동 추천 채널 · 하루 1번 · **하루 최대 300**(`discover.py` 의 `AUTO_DAILY_UNITS`) |
| videos.list (인기 영상 태그) | 50개당 1 | 처음 보는 인기 영상만 (보통 하루 4~12) |
| search.list (+ videos.list 1) | 101 | 추천이 모자란 채널만 · 채널당 하루 1회 · **하루 최대 5회**(`yt.py` 의 `SEARCH_DAILY_MAX`) |

- 하루 예상: 직접 넣은 채널 6개 약 20단위 + 자동 추천 30개 약 90단위(상한 300) + 검색 최대 505단위 = **보통 약 620단위 · 최대 약 830단위**.
- 사용 기록: `logs/quota.log` (키 값은 남기지 않아요). 검색 상한을 늘리려면 총괄 세션에 먼저 알려요.

## 파일
| 파일 | 하는 일 |
|---|---|
| `sources.py` | 채널 목록 읽기(한 곳): `channels.txt` + 구글 시트(`sheet_url.txt` 또는 환경 변수 `CHANNELS_CSV_URL`) |
| `sheet_url.txt` | 구글 시트 주소 한 줄(비워 두면 안 씀) |
| `hooks.py` | 터진 영상 자막 첫 5초(yt-dlp · 하루 10개) |
| `yt.py` | API 호출 · 할당량 기록 · 검색 상한 · 오류에서 키 지우기 · 자동 추천 몫 따로 세기(`bucket="auto"`) |
| `ig_tags.py` · `tt_tags.py` · `tt_collect.js` · `wide.py` | 넓게 모으기(Instagram 공식 해시태그 검색 · TikTok 내장 브라우저 해시태그 목록 · '이번 달 TOP' 전체) |
| `snapshot.mjs` · `snapshot_deploy.py` · `snapshot_tools/` | 언제나 열리는 보기 사본(암호화 · Cloudflare Pages `ghs-tracker`) |
| `speed.py` | 뜨는 속도 공통 계산(하루 증가 · 시간당 · 빨리 크는 순) |
| `monthly.py` | 이번 달 TOP(플랫폼 · 달별 늘어난 조회수 순 · 날마다 기록만) |
| `buzz.py` | 우리 분야 유행(팔로잉 TikTok · Instagram 해시태그 · 계정 수 순 · 새로 뜸) |
| `ig_ref.py` | 인스타 저장 레퍼런스 묶음([A] 넣기 · [B] 하루 100곳 확인 · 150곳 채우기 · 추천 후보) |
| `tiktok.py` | TikTok 계정 수집(yt-dlp · 로그인/쿠키 X · 하루 1회 · 200계정 × 15개 · 40분 · 연속 실패 멈춤) · 실패 표시 · 사흘 연속 실패 알림 |
| `instagram.py` | Instagram 계정 수집(Meta Graph API business_discovery · 무료 · 하루 1회 · 30계정 × 25개) · 프로페셔널 아님 표시 · 사흘 연속 실패 알림 · 열쇠 기한 경고 |
| `social.py` | 추적 채널 소개글의 TikTok · Instagram 주소 → 추천 후보(자동으로 안 넣음) |
| `discover.py` | 자동 추천: 다른 탭 자료 읽기 · 점수 · 근거 한 줄 · 목록(고정 · 빼기 · 교체) · 300단위 안에서 수집 |
| `server.py` | 화면 서버(127.0.0.1:8790 · Funnel 로 밖에서) + 잠금 · `/login` + `/api/auto`(열 때마다 계산) · 고정 · 빼기 |
| `cache/` | 대시보드 저장소에서 복사해 온 읽기 전용 자료 |
| `collect.py` | 수집 → 분석 → `web/report.json`. `--report-only` 는 API · yt-dlp 없이 화면 데이터만 다시 만듦 |
| `analyze.py` | N배 점수 · 같은 나이 비교 · 잘 된 까닭 · 근거 줄 · 트렌드 겹침 · 추천 · 영감 피드 · 훅 패턴 (API 호출 없음) |
| `web/index.html` | 화면(루트 `design_공통스타일.css` 를 맨 앞에 그대로 붙임 · 맨 위 공통 메뉴 + 공통 잠금) |
| `data/tracker.db` | 날마다 기록(채널 · 영상 조회수+잰 시각 · 검색 캐시 · 훅 자막 · 할당량) |

- git 저장소 없음(시험판은 로컬만). 실패해도 기존 기록은 지우지 않아요.

## 우리 취향 · TikTok 넓게 모으기(계정 기반) (2026-12-08)
- `taste.py`: 취향 지문 `taste_profile.json`(맥에만) — 팀 TikTok 좋아요 · 즐겨찾기 · IG 저장 태그 + 그 계정들 실제 영상 태그 + 우리 분야 씨앗 + 👍 표시. 우리 팀 영상은 `our_style` 로 따로. analyze 때마다 새로 만들고 모든 영상 줄에 `taste`(0~3) · `stars` · `taste_hit` 를 붙여요. 화면: '★ 우리 취향' 칩(★★ 이상) · '우리 취향 순'.
- `tt_wide.py`: TikTok 넓게 모으기 = 팀 좋아요 · 즐겨찾기 계정(§B 58곳 · 팔로우 안 한 곳) yt-dlp · 하루 새 계정 30곳(아래 '넓힘') · 이틀마다 다시 · 429 면 그 회차 멈춤. TikTok 추적 수집(08:40 · 14:40) 뒤에 이어서 돌아요. 이 영상들은 '이번 달 TOP' TikTok 전체에만(조회수 순) · 추적 목록에는 안 섞임. '자동 추천' 탭에서 빼기 · 다시 넣기 · 닮은 계정 후보(★★ 영상이 이름을 적은 계정) → 넓게 모음에 넣기(`POST /api/wide/tt` · 로그인 뒤만).
- `ig_tags.py`: 7일 28개 안에서 취향 지문 위쪽 태그를 먼저 써요(IG 주제는 남은 자리에서).
- 👍 우리 취향(⑥): 영감 피드 · 이번 달 TOP 줄의 👍 → `POST /api/taste/vote`(로그인 뒤만 · 영상 글은 맥 DB 에서 찾음) → `taste_vote` 표 → 다음 화면 자료 만들 때 지문(태그 무게 · 계정 +0.9)에 더해요.
- 주간 브리프 v2: `weekly_brief/<이름>.json` 이 있으면 카드 화면 · 썸네일은 `/api/brief_thumb`(thumbs/ 바로 안 · 로그인 뒤만) · 사본은 360px 로 줄여 brief.enc 안에.
- 해시태그 페이지 읽기(`tt_tags.py` · `tt_collect.js`)는 멈춤(12/8 캡차 · 다시 시도하지 않음).
- **넓게 모으기 넓힘(12/8 총괄 · 급함)**: 하루 새 계정 30곳(08:40 · 14:40 두 번에 15곳씩) · 전체 600곳 · 한 회차에 5곳 넘게 해 보고 20% 넘게 실패하면 그날은 멈춤. 출처 순서: (a) §B 58곳 → (b) 키워드 랭킹 · 대시보드 TikTok 작성자 중 ★ 붙은 곳(`src=keyword`) → (c) HypeAuditor TikTok(`market_ext/hypeauditor_tiktok_*.json` 최신 · 비서 1 · 매주 월) 중 우리 분야(`field`) 또는 이름이 취향 단어에 맞는 곳(`src=hypeauditor` · 우리 팀은 뺌). '이번 달 TOP' TikTok '전체' = 넓게 모음 + 추적 계정(조회수 순).

## 채널 학습 칸 (2026-12-08 · 총괄 · `채널학습_입력칸_제안_2026-12-08.md`)
- `#add=주소` 로 열면 위 주소 칸만 미리 채우고 그리로 내려가요. **저절로 넣지 않아요** — [추가]를 눌러야 들어가요(남의 링크로 몰래 넣기 방지). 주소창의 `#` 은 바로 지워요. 보기 사본에서는 실시간 화면으로 가는 링크만 보여요.
- 학습 기록 `learn_log` 표(`learnlog.py` · 지우지 않음) → 보고서 `learned`(최근 10 · 이름 · 플랫폼 · 날짜 · 상태) → 화면 '최근 학습한 채널' · 보기 사본(report.enc · report_<플랫폼>.enc).
- 학습 끝난 채널(우리 팀 · 실패 · 목록에서 뺀 것 제외)은 취향 지문에 '학습' 몫으로 더해요: 그 채널 영상 태그 × 3(채널 수로 셈) · 계정 점수 0.8(`accounts.learned`). 우리 팀 채널은 비교용으로만(our_style).
- **빌리 · 도우인 학습(12/8)**: 학습 끝난 빌리 · 도우인 채널(열쇠 = 주소 소문자)도 같은 몫(영상 제목 + 한국어 풀이의 해시태그 · 【주제어】《작품명》 · IP 이름 × 3 · 계정 0.8). 그 채널 영상(report_china)에도 `taste` · `stars`.
- **🎯 우리 채널과 닮음(12/8 · `Scorer.like_us` · ★ 와 따로)**: 남의 영상마다 `like_us`(0~3) · `like_us_lv` · `like_us_why`(최대 3). 재료 = 우리 팀 영상 태그(영상 3개 이상 · 팀 이름 태그 뺌) · 팀 제목의 IP 이름 · 우리 길이 중간값. 우리 팀 영상은 null. 화면: 영감 피드 '🎯 닮은 순' · '🎯 닮음'(🎯2 이상) 칩 · 줄마다 🎯 배지.
- **가벼운 취향(12/8)**: 보기 사본 `data/taste_lite.enc`(태그 위 300 · IP · 길이 · ★ 기준만 · 계정 · 팀 · 개인 저장 몫 뺌) → 대시보드 ①② · ◆ 가 브라우저에서 ★ 계산.
- 제목 번역(`ko_title.py`)은 우리 팀 줄(own)과 그 아래를 보내지 않고, 이미 옮겨 둔 팀 제목은 지워요(12/8).
- **이번 달 추천 영상 `recs`(12/8 · `analyze._recs`)**: 추적 · 학습 · 자동 추천 채널의 이번 달 줄 + 넓게 모음에서 최근 30일 남의 영상 → 늘어난 수 × ★ × 🎯 + 평소의 N배 + 짧은 영상 → 플랫폼별 30개(한 채널 2개까지) · 빌리 · 도우인도 같은 모양. 보기 사본 report_<플랫폼>.enc · report_china.enc 의 `recs`(대시보드 ③ 메인 표).
- **IG 못 읽는 계정 → 비서 읽기(12/8 · 넘겨주기 H1 · H2)**: `learnlog.sync_personal_ig` 가 정기 수집(ig_accounts notpro) · 저장 [B] 확인(ig_ref notpro) 끝마다 전부 되짚어 읽기목록에 없는 곳만 personal:true 로 더해요(사용자 · 부계정 · 우리 팀 계정 빼고). 비서가 읽은 파일은 읽기목록의 개인 계정도 받아요(`ig_personal._listed`).
- **비서 파일 바로 받기(12/8 · `server._watch_market`)**: 서버가 90초마다 `market_ext/` 의 `instagram_personal_*` · `bilibili_*` · `douyin_*` 파일을 보고, 받은 기록과 다른(새 · 바뀐) 파일이 있으면 곧바로 받아 넣고(표지 그림은 LOCK 밖에서) 화면 자료 · 보기 사본을 다시 만들어요(같은 판은 3번까지). 보고서를 다시 만들 때도 그대로 받아요.
- **추천 후보(비슷한 채널 · 12/8 · `suggest.py` · 자료 약속 루트 `자료형식_후보채널.md` · 넘겨주기 H18)**: 여러 세션이 `market_ext/candidates/<출처>_YYYY-MM-DD.json` 에 후보를 쓰면 계정 추적이 합쳐요(최근 7일 · 출처마다 최신 파일 · 파일 3MB · 줄 500 상한 · 주소는 받은 것 대신 id 로 다시 만듦). 빼는 곳: 이미 추적(YouTube · TikTok · IG 목록 · 자동 추천 on/removed/kids · 학습 채널) · 사람이 목록에서 뺀 곳 · [빼기] 누른 곳(`suggest_state`) · 우리 팀 · 어린이용(파일 표시 · `discover.kids_reason` · madeForKids). 점수 = 출처 수×2 + 근거 횟수×0.4(최대 10) + ★ 평균×1.5 + 🎯 평균×2 + log(최고 조회수)×0.3 + 우리 분야 6(아님 −4) · 위 YouTube 35 · TikTok 15 · Instagram 15곳만(출처 2곳 이상 겹친 후보 먼저 · 한 출처뿐인 후보는 그 출처당 절반까지 · 출처 쏠림 방지). 계정 추적 자신의 출처(비용 0): `tracker_mentions`(추적 TikTok · IG 캡션 @언급 · 두 계정 이상) · `tracker_ttwide`(TikTok 넓게 모음 작성자 중 ★ 평균 1.5 이상 또는 🎯2 영상). 이름 · 영상 주소만 있는 YouTube 후보는 videos.list(50개 1단위 · 하루 10단위 · quota `suggest:videos`)로 채널 id 확인 · id 를 아는 후보도 대표 영상 제목을 받아 ★ · 🎯 를 재요(서버가 새 파일을 보면 + 매일 수집). 화면 '추천 후보' 탭: [추가](`POST /api/suggest {platform, id, action:"add"}` → 주소 넣기와 같은 `_list_add` · 학습 시작) · [빼기](`dismiss` · 다시 안 보임) · [왜 추천](출처별 까닭 · 근거). **자동으로 넣지 않아요.** 보기 사본 `data/suggest.enc` + report_<플랫폼>.enc `suggest`.
- **추천 후보 더 찾기(12/8 · 총괄 ③④⑤②)**:
  - ③ 취향 검색 `tracker_search`: 매일 수집 때 하루 1회만 search.list(하루 5회 상한 **안** · 채널별 검색 추천보다 먼저) · 검색어 = 우리 팀 영상 태그 · IP 중 남의 영상 취향에도 있는 것(`search_queries` · 예 #roblox · #robloxanimation · #minecraftanimation · #poppyplaytime · #forsaken)을 날마다 돌려 가며 · 최근 7일 쇼츠 조회수 순 25개 → 채널별 후보(videos.list 1단위로 madeForKids · 제목) · 같은 날 두 번 안 부름(`suggest_search`) · 7일 치 파일을 다 읽음.
  - ④ 추천 채널 칸 `tracker_sections`: 월별 기준 237곳(`youtube_monthly/ref_channels.json` 읽기만 · 팀 · 어린이용 빼고) + 추적 YouTube 채널의 channelSections(1단위)를 채널마다 7일에 한 번 · 하루 100단위까지(이름 확인 channels.list 몫 10 남김) → 여러 채널이 '추천 채널' 칸에 건 곳(`suggest_sections` · `suggest_chan`) · 그 후보는 업로드 목록 최근 영상 1개(playlistItems 채널마다 1 + videos 묶음 1 · 하루 ≤20단위 · `suggest_rep`)로 ★ · 🎯 를 재요.
  - ⑤ IG @언급 `tracker_igmention`: 추적 IG 캡션 + 넓게 모음(해시태그) 캡션의 @언급(이메일 빼고) → Instagram 수집 회차마다 7곳(하루 약 20회 · 사용률 80% 넘으면 멈춤 · 같은 계정 30일에 한 번) business_discovery → 프로(팔로워 · 최근 캡션 ★) · 개인('[추가]하면 비서가 읽어요' · 저절로 읽기 목록에 넣지 않음 — 넣으면 `ig_personal.adopt` 가 목록에 자동으로 더해서). TikTok 넓게 모음 작성자는 `tracker_ttwide`(①에서 같이).
  - ② YouTube 7일 시험 추적 `suggest.trial`: **기본 꺼짐** — `account_tracker/suggest_trial.on` 파일이 있을 때만(총괄이 후보 품질을 3일 본 뒤 켬). 켜지면 매일 수집 때 우리 분야 · ★ 평균 1.5 이상 또는 🎯 평균 1 이상 YouTube 후보 3곳을 목록에 넣고(메모 '추천 후보 7일 시험'), 7일 뒤 모은 영상의 ★ 평균 < 1.5 · 🎯2 영상 0이면 목록에서 뺌(모은 기록은 남김 · 영상이 아직 없으면 판단 미룸). 끄기 = 그 파일 지우기.
- **IG 개인 릴스 → 이번 달 추천(12/8 · 총괄 · 사용자 승인 · 넘겨주기 H17)**: 올린 날짜가 안 보여서 처음 읽은 날을 발견일(`found` · 화면 '발견 N일')로 써요. `ig_personal.growth` 가 같은 릴스의 가장 최근 두 회차 조회수 차이 ÷ 날수 = 하루 증가(`gain_day` · 줄면 0 · 화면 숫자 반올림 때문에 1,000 아래 변화는 안 보일 수 있음) · 평소 = 그 계정 릴스 하루 증가의 중앙값(릴스 3개 이상 · 0 보다 클 때) · `mult` = 하루 증가 ÷ 평소. 회차가 하나뿐이면 `cmp:"wait"`(비교 기다림 · 추천에 안 넣음). `_recs` 는 발견 30일 안 · 하루 증가 > 0 인 릴스를 넣고(점수 눈금 = 하루 증가 × 30 · 전체 조회수 넘지 않게), 평소의 1.5배 이상이면 ★·🎯 처럼 앞쪽으로 보고 6자리(`REC_PERS`)까지 꼭 넣어요(한 계정 2개). 줄 칸: `src:"personal"` · `personal:true` · `id:"p_<코드>"` · `title:"@핸들 릴스"` · `published:null` · `gain`=`gain_day` · `found` · `found_days` · `usual` · `mult` · `why`(예 '평소의 8.6배 · 하루 +3만 · 개인 계정 · 발견 2일').
- **IG 개인 계정 되짚기(`ig_personal.adopt`)**: 읽기 목록의 개인 계정을 목록(channels.txt · 한 번도 목록에 없던 곳만 · 사용자가 뺀 곳은 다시 안 넣음)과 학습 기록(queued → 파일이 들어오면 done)에 채워 Instagram ③ 에 '학습' 계정으로 보여요. 릴스 표지는 `data/thumbs/ig/p_<코드>.jpg` 로 받아 화면 · 보기 사본(학습 카드 recent 3)에 써요.
- channels.txt 를 고치는 곳(서버 넣기 · 빼기 · ig_ref · adopt)은 `sources.list_lock()`(파일 잠금)으로 겹치지 않게 해요.
- 빌리빌리 `space.bilibili.com/숫자` · 도우인 `douyin.com/user/…`: API 를 쓰지 않아요 → 루트 `market_ext/읽기목록.json` `{note, updated, items:[{platform, url, added}]}` 에 더하기만(최대 200 · 같은 주소 한 번) → 비서가 다음 읽기 회차(빌리빌리 매일 9시 · 도우인 월 · 목 9시)부터 같이 읽어요.
- Instagram 개인 계정(프로페셔널 아님)은 business_discovery 가 못 읽어요 → 그 까닭을 쉬운 말로 알리고, 읽기 목록에 `{platform:"instagram", url, added, personal:true}` 로 쌓아요("부계정 준비 뒤 읽어요" · 비서가 IG 부계정으로 공개 프로필 읽기).
- **🏠 에서 바로 넣기(12/8 사용자 결정 · 새 탭 없이 🏠 안에서 끝)**: `POST /api/learn_from_site` `{url, platform?}` · `Authorization: Bearer <공통 비밀번호>`(쿠키 X) · Origin 은 `https://ghscontents.pages.dev` · `https://trend-dashboard-df3.pages.dev` 만(OPTIONS 미리 묻기도 이 둘 · 이 두 길만) · 틀리면 로그인과 같은 시도 제한(10분 5번 → 15분 잠금 · 429) · 안에서는 화면 '주소 넣기'와 같은 `_list_add`(상한 · 한 번에 하나 · 우리 팀 표시 없음) → `{ok, id?, kind, name, msg, status, state, step, why, reason, platform, tab}` 또는 `{ok:false, error, …}`(400 · 403 · 409 · 401 · 429). 상태: `GET /api/learn?id=` 같은 머리 · 출처 → `{status: ing|done|fail(예전 그대로), state: ing|done|dup|wait|fail, step: send|check|learn, why(=reason): gone|full|busy|null, platform, tab, name, msg, plus?}`. dup = 이미 목록 · 이미 읽기 목록 · wait = 빌리 · 도우인 · IG 개인 계정(읽기 목록에 넣음). plus = 학습 바로 뒤 다시 계산한 자료에서 새로 ★★ 이상이 된 영상 수(learn_log.plus · plus_by) → 보고서 `learn_gain`(최근 7일 합 · 🏠 '+N'). 빌리빌리 안내 '내일 9시 읽기부터' · 도우인 '다음 월 · 목 9시 읽기부터'. 비밀번호 값은 로그 · 응답에 남기지 않아요. `#add=` 미리 채우기는 남겨 둠(해 없음).
- 보고서 채널 줄(③ 계정 목록)에 학습 칸으로 넣은 채널이면 `learned:true` · `learned_at:"YYYY-MM-DD"`.
- **인스타 내 저장 · 좋아요 새것(12/8 · `ig_mysave.py` · 사용자 지시)**: 비서2 가 월 · 목 9시 사용자 개인 인스타의 새 저장 · 좋아요를 읽어 루트 `인스타_내저장_갱신/YYYY-MM-DD.json`(git 밖 · 공개 금지 · 형식 `인스타_내저장_갱신_읽는법.md`). 취향: 계정 몫(저장 0.9 · 좋아요 0.7 · 2번 넘으면 1) · 캡션 태그(게시물 수 · 기준 목록 태그와 같은 무게) → ig_tags 순서 · ★ · 원본 오디오 이름은 `taste_profile.audio`(참고 · 모은 영상에 오디오 이름이 없어 아직 ★ 에는 안 씀). Instagram 수집 때 새 계정을 한 번에 15곳 Meta 로 나눠(가벼운 호출 · 무료): 프로페셔널 → '자동 추천' 탭 후보([넣기] 눌러야 추적) · 개인 → `market_ext/읽기목록.json` personal:true(부계정이 매일 9시 읽기) · 남의 원본 오디오 주인 → '닮은 계정' 후보만. 사용자 · 부계정 · 우리 팀 계정은 넣지 않음. 이 파일 내용은 report.json · 보기 사본에 넣지 않아요(맥 서버 '자동 추천' 탭 · taste_profile 만).
- **Instagram 개인 계정(12/8 · `ig_personal.py`)**: 비서가 부계정 `daram_gh`(내장 브라우저)로 매일 9시(놓친 날 13시) 최대 10곳 공개 릴스 화면을 읽어 `market_ext/instagram_personal_YYYY-MM-DD.json`(형식 `market_ext/instagram_personal_읽는법.md`)에 저장 → 화면 자료를 만들 때 새 파일만 받아요(목록에 있는 IG 계정만 · 2MB · 계정당 릴스 24개까지 · 릴스 주소 모양 검사). 팔로워 · 게시물 수 → `ig_account_daily` · 릴스 조회수 → `ig_personal_daily`(날짜별 · 지우지 않음). IG ③ 계정 줄에 `personal:true` · `reels:[{url, views, views_text, pos}]`(화면 순서 · 올린 날짜가 없어 N배 · 나이 분석은 안 함) · `stats.views` = 릴스 조회수 합. 학습 기록은 '읽기 목록' → 첫 파일이 들어오면 '끝'(비공개면 '실패' · 까닭). 취향은 계정 몫(0.8)만(캡션 태그 없음).

## 표지 그림 파일로 받아 두기 (2026-12-08 · 총괄 '그림 없음 해결' · 비용 0)
- TikTok · Instagram 썸네일 주소는 서명이라 약 2일 뒤 403 이 나요. 수집 때 받은 주소로 바로 그림을 받아 `data/thumbs/tt|ig/<id>.jpg`(긴 변 320 · JPEG · 한 장 약 22KB)로 둬요(`thumbs.py`). 새 API 호출 0 — IG 는 같은 business_discovery 호출에 `thumbnail_url,media_url` 칸만 더함 · TikTok 은 같은 yt-dlp 결과의 표지 주소.
- DB 칸: `tt_videos.thumb_file` · `ig_media.thumb` + `thumb_file` · `ig_tag_media.thumb` + `thumb_file`(사진 · 묶음 인기 게시물만 · 해시태그 API 에는 영상 표지 칸이 없음). TikTok 은 올린 지 1년 안 영상만.
- 화면: `thumb_local` 이 있으면 `/api/thumb?f=tt/<id>.jpg`(로그인 뒤 · 폴더 밖 못 읽음). 보기 사본: 이번 달 TOP(늘어난 수 · 취향 위 20씩) · 우리 팀 · 학습 채널 몫만 긴 변 160 그림으로 암호화 자료 안에(data:).
- 사본 `data/learn.enc`: 🏠 학습 칸용 아주 작은 파일(learned · learn_gain 만).
- 받기 안전: https · 그림 CDN 주소만 · 사용자 정보 · 다른 포트 거절 · 3MB · 30초 · 그림 형식만 · sips 로 다시 저장.
- **검은 · 빈 그림 막기(12/8 · 총괄 '그림 검사')**: TikTok 표지 후보를 cover → dynamicCover → originCover 차례로 받아요. 4KB 미만이거나 한 색(32×32 로 줄여 세 색 퍼짐 0.5 미만)이면 다음 후보 · 다 안 되면 작아도 한 색이 아닌 그림 · 그래도 없으면 thumb_file 을 비워 '그림 없음'으로 두고 하루 1번 · 최대 3일 다시(`tt_thumb_try`). IG 는 thumbnail_url → (영상이 아니면) media_url · 최대 3일 다시(`ig_thumb_try`). TikTok oEmbed 는 이제 thumbnail_url 을 주지 않아 대신 그 영상 하나를 yt-dlp 로 다시 읽어요.
- **그림 고침 30분 주기(`thumb_heal.py` · 12/8 · 총괄 · 사용자 '표지 문제를 주기적으로 점검하고 실시간으로 처리')**: 보기 사본 30분 주기(`snapshot_deploy.py` 의 `heal()`) 바로 앞에서 돌아요. TikTok(1년 안) · IG(지금 추적 계정) 중 파일 없음 · 4KB 미만 · 한 색 그림을 화면에 보이는 것부터 한 번에 30장까지 다시 받아요(TikTok 저장 주소 → yt-dlp 다시 읽기 8개까지 · 5~9초 쉼 · 막힘 2번이면 멈춤 · TikTok 수집 중이면 건너뜀). 표지 후보가 모두 까만 영상(Glitch 처럼 첫 장면이 검정)은 가장 작은 화질을 맥 임시 폴더에 받아 1초 · 1/4 · 1/2 지점 장면을 그림으로(한 번에 3개 · 받은 영상은 바로 지움 · `tt_cover_blank` 에 적고 원래 표지 주소는 화면에 안 씀). IG 영상인데 표지 주소가 없으면 수집 때 media_url 의 1초 장면(계정마다 5개). 못 찾으면 하루 1번 · 최대 3일. 이미 받은 그림의 한 색 검사는 새로 생긴 · 바뀐 파일만(`thumb_checked`). 고친 게 있으면 보고서를 다시 만들고 사본을 올려요. 표지 일감 파일 `thumb_task.json`(`{"tt":[id…], "ig":[id…]}`)이 있으면 그것부터. 기록 `logs/thumb_heal.log` · 마지막 결과 `data/thumb_heal.json`. TikTok 채널 얼굴 그림은 yt-dlp 결과에 없고 TikTok robots.txt 가 Claude 계열을 막아 프로필 페이지는 읽지 않아요.
- **화면 뒤로 가기(12/8)**: 탭 · 채널 고르기 · 플랫폼 칩을 바꿀 때마다 브라우저 기록에 남겨 마우스 뒤로 버튼 · ⌘[ · ⌥← 로 앞 화면에 돌아와요(맥 화면 · 보기 사본 둘 다 · 키는 가로채지 않음 · 미리보기 창은 뒤로 한 번에 먼저 닫힘).
- **빈 제목 대신 글(`title_fallback`)**: 제목이 빈 TikTok 영상 줄에 '채널명 · 12/4 영상'(보고서 · 사본 · 화면은 `title || title_fallback`).
- **바깥 IG 게시물 표지 · 계정 소개(`ig_lookup.py` · 12/8 · 총괄 지시 · 비용 0)**: 대시보드 `data/market` 의 IG 이번 달 TOP · Spytrend 게시물 주소 → 그 계정 business_discovery 최근 25개(같은 호출에 이름 · 소개 · 웹사이트 · 글 25개)에서 같은 permalink 의 표지 → `data/thumbs/ig/x_<코드>.jpg`. 하루 40계정 · 사용률 70% 넘으면 멈춤 · 한 번 6분 · 연달아 8번 못 읽으면 멈춤 · 개인 · 없는 계정은 30일 · 25개 밖은 7일 다시 안 물음. IG 수집(08:50 · 12:50 · 16:50) 끝에 돌아요. 결과 `data/ig_cover_lookup.json` = `{at, rule, n, found, items:{게시물 주소:{thumb, status, account, at}}}` · `data/ig_account_profile.json` = `{계정:{bio, name, website, captions[], at}}`(원문은 밖에 안 올림 · 키워드 세션이 맥에서 읽기만).

## YouTube 매일 아침 자동 수집 (2026-12-08 · 총괄 · 사용자 승인)
- `python3 -B collect.py --youtube-only`: 추적 채널의 하루 숫자(channel_daily) · 최근 영상 숫자(video_daily)만 모아요. channels.list(50개 묶음) · playlistItems · videos.list 만 · search.list · 자동 추천 · 훅 자막은 안 함.
- 같은 날 이미 모았으면(활성 채널 90% 이상이 오늘 기록) 건너뜀(`--force` 면 다시). 실패해도 기존 기록은 그대로 · TikTok · Instagram 문제 줄은 그대로 둠.
- 실제 단위(12/8 첫 실행): 480(channels 5 · playlistItems 237 · videos 238) · 237채널.
- 예약: launchd `com.ghs.account-tracker-youtube` 매일 08:45 · `ops_check/catchup.py --name tracker-youtube --slots 08:45` 로 감쌈 · 기록 logs/youtube.*.log (plist 설치는 사용자 허락 뒤).

## 영감 피드 먼저 · 빌리빌리 · 도우인 채널 (2026-12-08 · 총괄 · 사용자 지시 · 비용 0 · API 0)
- 목적: 우리 채널 분석보다 **넓고 편하게 스토밍 후보 영상 보기**. 탭 순서 = 영감 피드 → 채널별 보기 → 나머지. 처음 열면 영감 피드(저장 키 `at_view2` · 예전 `at_view` 는 안 읽음).
- 채널 목록에서 우리 팀은 맨 아래(지우지 않음 · '우리 팀' 배지 · 거르기 그대로). 채널별 보기의 기본 선택은 우리 팀이 아닌 첫 채널.
- `china.py`: 비서가 내장 브라우저로 읽은 `../market_ext/bilibili_날짜.json`(spaces) · `douyin_날짜.json`(creators 중 `learned: true` 만)을 수집 · 다시 만들기 때 읽어 `cn_channels` · `cn_videos` · `cn_*_daily` 에 넣어요(바뀐 파일만 · 60일 안 · 8MB 이하 · 채널 30 · 영상 30). 숫자: 빌리빌리 = 재생 수 · 도우인 = 좋아요(재생 수가 안 보여서). 올린 날짜가 안 보이는 영상은 보관만 하고 N배 계산에서 빼요.
- 표지 · 채널 그림은 긴 변 160 으로 `data/thumbs/bl|dy|cn/` 에. 보기 사본에는 채널 그림 + 채널마다 숫자 위 12개만 작은 그림으로 넣어요.
- 🏠 채널 학습에서 빌리 · 도우인 주소를 넣으면 '대기' → 첫 파일이 들어오면 '읽음 · 영상 N개'.
- 영감 피드 · 채널별 보기에 플랫폼 칩 '빌리빌리' · '도우인'. 다운로더 '받기'는 빌리빌리만, 댓글 분석 · 👍 취향 표시는 빼요.

## 미리보기 창 · 제목 번역 · 이름 바로 확인 (2026-12-08 · 총괄 · 사용자 지시 · 비용 0)
- **미리보기 창**: 영감 피드 · 채널별 보기 · 이번 달 TOP(추적 · 해시태그 둘 다)의 영상 줄을 누르면 새 탭 대신 페이지 위 창(대시보드 guide.html 의 cv* 창과 같은 모양). 공식 퍼가기 플레이어(YouTube embed · TikTok player/v1 · Instagram embed · 빌리 player · 도우인 open player) · 재생이 안 되는 줄은 큰 표지 + '원본 보러 가기'. Esc · 바깥 · ✕ · 뒤로 가기로 닫힘 · Ctrl/⌘/Shift · 가운데 클릭은 예전처럼 새 탭. 보기 사본에도 같아요.
- **제목 번역(`ko_title.py`)**: 한글이 거의 없는 제목을 이 맥의 `claude -p`(haiku · 도구 없음 · 추가 요금 없음)로 짧은 한국어로. TikTok · Instagram · YouTube 수집 끝(화면 다시 만들기 직전)에 한 번 120개까지 · DB `ko_titles` 에 남겨 다시 묻지 않음. 화면 자료의 영상 줄에 `ko_title` 칸 → 창 제목(원래 제목은 아래 작게).
- **이름 바로 확인(`peek.py` · GET `/api/learn_peek?url=`)**: 🏠 학습 칸(대시보드 두 출처 · Bearer · 시도 제한)이 넣기 전에 이름을 보여 줄 때 씀. 우리 DB 먼저 → 없으면 YouTube channels.list(1단위 · 하루 50번 · 할당량 표 `peek:channels`) · TikTok yt-dlp 공개 프로필(영상 1개 · 한 번에 하나) · Instagram business_discovery(개인 · 없는 이름은 '열어 확인') · 빌리 · 도우인은 우리 자료에 있을 때만. 밖에 묻는 확인은 1분 20번까지 · 결과 6시간 맡아 둠.
- **학습 줄(learned)**: 모든 플랫폼이 주소마다 최근 한 줄 · YouTube · TikTok · Instagram 30 + 빌리 · 도우인 30. 보기 사본 report_<플랫폼>.enc 의 학습 채널에는 `recent`(최근 3개 · report_china 와 같은 칸) · `new_7d`(최근 7일 올린 수).

## 조회수 믿음 다섯 가지 (2026-12-08 · 총괄 승인 · 비용 0 · 늘어난 호출은 아래 표대로)
1. **시각 맞추기:** `speed.value_at(snaps, 시각)` — 다른 출처가 읽은 시각의 우리 값(앞뒤 기록 직선 보간 · 마지막 기록 뒤 48시간까지). 채널 영상에 `read_at`(마지막으로 읽은 시각). 교차 확인 통계는 `data/field_miss.json` 의 `crosscheck`(raw = 같은 날 마지막 기록 · aligned = 맞춘 값 · 중앙값 · 90% · 최대 · 5% 안 비율).
2. **굳은 값 표시:** 이번 달 TOP 줄에 `stale` — `window`(최근 목록 창 밖이라 갱신 멈춤) · `late`(그 플랫폼 마지막 성공 수집이 어제보다 앞) · 화면 '갱신 멈춤' · '자료 늦음' · 이번 달 늘어난 수는 비움. 추천(③)에서도 뺌.
3. **릴스 반올림:** 개인 릴스 화면 숫자('27.8만' = 1,000 단위)보다 작은 변화는 `small` → 화면 '변화 작음' · 평소 · N배 · 추천에 안 씀(`ig_personal._step`).
4. **창 넓히기(꽉 찬 계정만):** YouTube 첫 쪽 50개가 모두 30일 안인 채널 하루 15곳까지 2쪽째(+1단위/곳 · 최대 +15단위/일 — 영상 통계까지 합치면 최대 약 +30) · TikTok 최근 15개가 모두 30일 안인 계정 30개씩(넓힌 계정 실패 2번이면 `tt_widen.off` 를 만들고 15로 되돌림 · 알림) · Instagram 최근 25개가 모두 30일 안인 계정 50개씩(호출 수 같음).
5. **분야 놓침률:** `missrate.py` → `data/field_miss.json`(아래) + 놓친 채널 → `market_ext/candidates/tracker_miss_날짜.json` → 추천 후보(H20 · 자동 추가 아님).
   - 읽는 곳: 대시보드 trends.db(맥 사본 `cache/trends.db` 또는 `../data/trends.db` 중 최신) 최신 날짜 YouTube 쇼츠 · 인기 영상 · TikTok 인기 영상 · 같은 영상 한 번.
   - 우리 분야: ★1 이상 · 🎯1 이상 · 게임 · Roblox · 애니 · 밈 낱말(어린이용 · '- Topic' 음원 채널 빼고).
   - 칸: `at` · `rule` · `source_dates` · `total{in_field, tracked, candidate, wide, missed, miss_rate, rows_read}` · `by_kind{youtube_shorts|youtube_video|tiktok_video: {date, in_field, tracked, candidate, wide, missed, miss_rate}}` · `missed_top[20]{platform, kind, region, best_rank, name, id, title, video_url, views, stars, like_us_lv}` · `crosscheck{raw, aligned}` · `candidates_file` · `candidates_written` · `history[90]{date, in_field, tracked, candidate, wide, missed, miss_rate}`.
   - 대시보드 `data/miss_rate.json`(바깥 순위 전체) · 월별 것과 겹치지 않아요 — 여기는 '우리 분야 · 추적/후보에 있나'만.

## 추천 후보 자동 추가 · 7일 시험 (2026-12-08 · 총괄 · 사용자 "자동으로 올려줄 수 있으면 그렇게 해" · 비용 0)
- 스위치: `suggest_trial.on`(세 플랫폼 공통 · 지우면 모두 멈춤) · 플랫폼 하나만 끄기 `suggest_trial_youtube.off` · `suggest_trial_tiktok.off` · `suggest_trial_instagram.off`(새로 넣기만 멈춤 · 7일 판정은 계속).
- 언제: 매일 YouTube 수집(`collect.py` · 08:45) 끝에 `suggest.trial()` 한 번.
- 하루: YouTube 3곳 · TikTok 2곳 · Instagram 2곳. 고르는 순서 = 두 출처 이상 겹친 후보 먼저 → 점수.
- 기준(세 플랫폼 같음): 우리 분야 · ★ 평균 1.5 이상 또는 🎯 평균 1 이상. 넣지 않는 곳: 우리 팀 · 이미 추적 · 한 번이라도 목록에 있었던 곳 · [빼기]하거나 한 번 다룬 후보(suggest_state) · 어린이용(mfk).
- TikTok: 하루 1번만 읽힘(같은 날 다시 안 읽음 · 기존 규칙) · 최근 이틀 막힘(ratelimit · error) 계정이 3곳 이상이면 새 시험을 쉼.
- Instagram: 프로 계정만(business_discovery · 확인은 하루 4번까지 · `suggest_ig`). 개인 계정은 자동으로 안 넣고 [추가] 버튼으로만.
- 7일 뒤: ★ 평균 1.5 이상 또는 🎯2 영상이 있으면 통과(학습 몫으로 · learn_log done) · 아니면 목록에서 빼요(모은 기록은 남김 · active=0). 영상이 아직 없으면 판정을 미뤄요.
- 보이는 곳: 채널 줄 `trial{state, since, until}` → 화면 '자동 추가 · 7일 시험 ~MM/DD' 배지 · 보기 사본 report_<플랫폼>.enc 채널 줄 · `learned[]` 줄 state `trial`(state_ko '자동 추가 · 7일 시험' · `auto_trial: true`) → 대시보드 #learned.
- 시험 중(state trial)은 취향 학습(learned())에 섞지 않아요 — 통과한 뒤에만.
- YouTube 할당량: 시험 채널 몫 하루 약 60단위 안(새 채널 3곳 × 수집).

## 개인 릴스 새 칸 (2026-12-09 부터 · 비서 2 `instagram_personal_*.json`)
- 릴스 `pinned`(📌 고정 · 화면 '📌 고정' · 평소 · N배 · 추천에서 뺌) · `read_at`(분까지 · 두 회차 사이 하루 증가를 실제 시간 차로 계산 · 6시간 넘을 때) · 계정 `reels_cap`(화면에 보이는 위 N개 · 최근 회차에 안 보인 릴스는 `stale:"window"` '갱신 멈춤' · 평소 · 추천에서 뺌).

## TikTok 바깥 위 20 다시 읽기 (2026-12-08 · 총괄 승인 · `tt_reread.py` · 비용 0 · Apify X)
- 대상: 대시보드 저장소 `data/market/vosscore_tiktok_weekly_*` · `buzzlytics_tiktok_weekly_*` 최신 파일의 '@작성자/video/번호' 주소 · 순위 순으로 두 출처를 번갈아 합쳐 20개까지.
- 언제: `collect.py --tiktok-only`(08:40 칸) 맨 앞에서 하루 1번 · 13시 넘으면 안 돎 · 오늘 파일이 있으면 건너뜀.
- 방법: yt-dlp 영상 하나씩(-J · 쿠키 · 로그인 X) · 5~9초 쉼 · 403 · 429 · 캡차 · 로그인 · 빈 결과가 2번이면 그날 멈춤(`blocked` 에 적음 · 우회 안 함).
- 결과: `../market_ext/tt_reread_YYYY-MM-DD.json` = `{read_at, source, rule, items:{번호:{url, views, likes, published, read_at, listed:{vosscore|buzzlytics: {file, rank, views, likes, posted}}, error?}}, blocked:{at, after, why}|null}` · 바깥 영상이라 팀 자료 아님 · 키워드 세션이 `data/market/` 으로 올림.
- 손으로 한 번: `python3 tt_reread.py --force`.

## 🎵 음악 추천 사본 (2026-12-08 · 음악 팀 부탁 · `data/music.enc`)
- `../music_taste/out/recs.json`(음악 팀이 매일 11:20 만듦 · `because` 에 씨앗 곡 = 팀 자료)을 보기 사본을 만들 때 같은 공통 비밀번호 · AES-GCM 으로 암호화해 `https://ghs-tracker.pages.dev/data/music.enc` 로 올려요. 대시보드 `music/` 화면이 풀어 써요(CORS 는 ghscontents · df3 만).
- recs.json 이 바뀌면 다음 30분 주기에 다시 올려요(stamp 에 포함). 없거나 깨졌으면 지난 music.enc 그대로. 씨앗 곡 이름도 평문 점검 표본에 넣었어요.
- 형식: `../music_taste/자료형식_music.md`. TikTok 저장 · 좋아요 음원(`data/tt_saved_music.json`)은 아직 없음 — 우리 수집은 공개 계정만 읽고, 저장 · 좋아요 목록은 로그인한 사람만 보여요.

## 취향 영상의 음원 (2026-12-08 · 총괄 · `taste_audio.py` · 비용 0)
- TikTok 수집(yt-dlp 목록)이 같은 결과의 `track` · `artists` · `album` 을 `tt_videos.music_title` · `music_artist` · `music_album` · `music_original`(오리지널 사운드면 1)에 저장해요(추가 호출 0).
- 보고서를 만들 때마다 ★★ 이상 TikTok 영상(우리 팀 제외)의 음원을 곡마다 묶어 `data/taste_audio.json`(맥 안 · 밖에 안 올림)으로 써요: `{version, at, rule, counts, original:{videos, songs}, items:[{title, artist, album, n_videos, stars(최고), stars_avg, platform:"tiktok", our_style(우리 팀 영상에도 쓰인 곡), examples[주소 ≤3]}]}` · 많이 쓰인 순. 오리지널 사운드는 items 에서 빼고 숫자만. Instagram 은 Graph API 에 음원 칸이 없어 건너뜀.
- 오리지널 사운드 판정은 `tiktok.ORIGINAL_RE`(한 · 영 · 러 · 폴 · 스페인 · 포르투갈 · 일 · 중 · 태 · 베트남 등 · 12/8 넓힘)로 하고, 보고서 때마다 제목으로 다시 확인해요. 12/8 첫 되채우기: 106계정 · 1,545영상 음원 채움 · 막힘 0 → 취향 곡 92 · 오리지널 674영상. 우리 팀(@ghs_korea)은 전부 자체 오리지널 사운드라 `our_style` 은 아직 0.
- 음악 팀 `music_taste` 가 이 파일을 씨앗으로 읽어요.

## 취향 학습 채널 전부 (2026-12-08 · `tastelist.py`)
- report `taste_channels` · 보기 사본 `learn.enc` — 기준(TikTok 팔로잉 분석 · IG 저장 목록 나눔 계정) · 학습 · 👍 · 시험 · 우리 팀 · 추적 · 정렬 재료(최근 30일 최고 조회수 · 이번 달 늘어난 수 · 최근 올린 날). 칸은 루트 `계정추적_보기사본_자료형식.md`.

## TOP '전체 기간(2024~)' 모으기 (2026-12-08 · 총괄 승인 · `alltime.py` · 비용 0)
- 계획: `../ops_check/개선제안/전체기간_누적_2026-12-08.md`. 매일 YouTube 수집(`collect.py --youtube-only` · 08:45 · catchup) 끝에 `alltime_step()` 이 이어서 돌아요(새 launchd 없음 · 실패해도 수집은 그대로).
- YouTube: 추적 채널(우리 팀 먼저) → 다 읽으면 넓은 목록(월별 Top 100 · 대시보드 trends.db · 비슷한 채널 후보 · data/market YouTube 주소 중 애니·게임 채널 · 채널 총 조회수 큰 순 · 상한 1,000 · 7일마다 다시 만듦)의 2024-01-01 이후 영상. playlistItems + videos.list 만(search.list 0). 채널마다 다음 쪽 표지를 남겨 다음 날 이어 읽어요.
- 할당량: quota 표에 `alltime:<method>` 로 따로 적고 하루 최대 1,500단위 · quota 표 오늘 합계가 9,000 넘으면 그날은 멈춤. 위 2,000개는 30일마다 누적 조회수를 다시 읽어요(약 40단위).
- 매일 수집이 읽은 2024~ 추적 채널 영상은 `sync_from_daily` 로 0단위 넘겨받아요(새 영상 · 더 새 조회수).
- 장르 `anime_game`: 분류 1 · 20 또는 제목 · 태그 말(`AG_RE`) → 채널의 애니·게임 비율 60% 이상이면 그 채널 영상도 → 위 1,000 안 또는 비율 30~60% 채널의 애매한 것만 맥 `claude -p`(haiku · 하루 200개) → 나머지는 아님.
- 저장: tracker.db `at_channels`(진행 · page_token · done) · `at_videos` · `at_meta`. 밖으로: `data/alltime_export.json`(맥 안) → `snapshot.mjs` 가 `data/alltime.enc` 로 암호화(형식 `../계정추적_보기사본_자료형식.md`). 기록 `logs/alltime.log`.
- TikTok: `collect.py --tiktok-only`(08:40 · 14:40) 끝에 추적 수집이 안 막혔을 때만 `alltime.run_platform("tiktok")` · 추적 169 → 넓게 모음 계정 순 · 하루 30계정 · 계정 사이 8~14초 · yt-dlp 정보만(`-j` 줄마다 · 2024 이전 영상이 나오면 멈춤(종료 코드 101 = 정상) · 맨 앞 고정 영상이 옛것이면 한 번 '건너뛰기'로 최대 600) · 연달아 2번 막히면(429 · 캡차 · 로그인) 그날 멈춤 · 우회 안 함.
- Instagram: `collect.py --instagram-only`(08:50 · 12:50 · 16:50) 끝에 `alltime.run_platform("instagram")` · business_discovery `media.limit(50).after(…)` 쪽 넘기기 · 하루 20계정(계정당 최대 20쪽 · 한 회차 최대 60호출) · 사용률 80% · 한도 · 만료 · 끊김이면 그 회차 멈춤(큰 쪽은 Meta 사용률이 빨리 올라 12/8 시험에서 25호출쯤에 85%) · 다음 쪽 표지를 남겨 이어 읽음 · 정렬은 좋아요.
- TikTok · IG 표지: 내보낼 때 이미 받은 그림 파일(`data/thumbs/tt|ig`)을 쓰고, 없으면 읽은 지 2일 안 주소로 한 번에 150장까지 받아 둠 · 사본은 플랫폼마다 위 400줄만 작은 data: 그림.
- 비서 2 바깥 묶음(12/8 밤 · 총괄): 보기 사본 30분 회차 앞(`snapshot_deploy.ext()` → `alltime.pull_ext()`)이 새 IG 릴스 파일(`market_ext/alltime_ig_reels_*.json`)을 읽고, TikTok 받기 · 릴스 줄의 표지(서명 주소 · 며칠 뒤 만료)를 순위와 상관없이 **읽은 지 3일 안**에 우리 사본으로 받아요(회차마다 800장 · 8분 상한 · 장르는 규칙만 · 채널 AI 는 매일 수집 때). TikTok 보내는 법은 `../market_ext/tiktok_alltime_보내는법.md`.
- 손으로: `python3 -B -c "import alltime; alltime.run()"`(오늘 몫만큼) · `python3 alltime.py --export-only`(장르 · 내보내기만).

## 시간당 조회수 v2 (2026-12-08 · 총괄 승인 · `vph.py` · 비용 0)
- 규칙은 `../design_공통기준.md` '뜨는 속도 v2' 한 곳: 지금 시간당 `vph` = 두 기록 차이 ÷ 시간(3~72시간 · 줄어든 값 버림) · `vph_avg` = 누적 ÷ 올린 뒤 시간 · `age_x` = 같은 나이 칸(24시간 · 1~3일 · 3~7일 · 7~30일 · 30일+) 가운데값 대비(가운데값은 5개 이상일 때 · 조회수 1,000 미만 · IG 좋아요+댓글 100 미만 뺌) · TikTok 올린 시각 = 영상 번호 >> 32 · IG 재생수가 없으면 좋아요+댓글(`vph_metric:"lc"`).
- 기록: tracker.db `vph_obs`(읽을 때마다 한 줄). 하루 표 3개에 SQLite 트리거를 걸어 같은 날 두 번 읽어도 따로 남겨요(수집 코드는 그대로 · 처음 한 번 옛 하루 기록을 넘겨받음).
- YouTube 시간당 레이더: 08:40 · 14:40 · 20:40 칸이 지났고 아직 안 돌았으면 보기 사본 30분 회차(`snapshot_deploy.radar()`)와 08:45 전체 기간 단계 앞에서 돌아요(새 launchd 없음 · 맥이 잠들었다 깨면 다음 회차에). 후보 = 7일 안 영상 ≤5,000(앞서 본 것 · 추적 채널 새 영상 · trends.db · 월별 이번 달 · data/market YouTube 파일 · 키워드 vph.json 의 youtube 키 · 음악 recs) · videos.list 50개에 1단위 · quota 표 `vph:videos` · 하루 ≤300단위 · 합계 9,000 넘으면 멈춤. 기록 `logs/vph.log`.
- 보고서를 만들 때마다 `vph.attach` 가 영상 줄에 `vph · vph_avg · age_x · vph_at` 을 붙이고 `report.vph_cover`(줄 · 지금 시간당 · 평균만) · `data/vph_export.json` → 사본 `data/vph.enc`. alltime 줄에도 같은 칸.
- 화면: '빨리 크는 순' → '시간당 높은 순'(vph → 없으면 '(평균)' → 옛 하루 값) · 🔥 n배 배지(age_x 3 이상 · 기존 배지 모양).
- 손으로: `python3 -B vph.py --radar --force`(레이더 한 번 · 몫 안에서) · `python3 -B vph.py`(묶음만 다시).

## 12/14 복구 메모 (총괄 지시)
- **Instagram 쉬는 중 스위치 `ig_pause.on`**: 파일이 있으면 `instagram._get`(IG Graph API 호출의 한 곳)이 인터넷에 나가지 않고 바로 멈춰요. 계정 수집 · 해시태그(`ig_tags`) · 전체 기간 IG · business_discovery(ig_ref · ig_mysave · ig_lookup · suggest · peek) · 서버 '넣기' 모두 해당. 계정 실패로 세지 않고, 태그 7일 몫도 쓰지 않아요. 화면 문제 목록에 'Instagram 쉬는 중' 한 줄. 까닭: Meta 개발자 계정 '비정상 활동 · 계정 확인 필요'(12/9~ · 사용자 몫). 풀리면 파일을 지우고 계정 5곳 시험 → 늘리기.
- Meta 가 `API access blocked`(오류 200)를 돌려주면 그 실행은 1시간 동안 더 부르지 않고 회차를 멈춰요(계정 실패로 안 셈).
- **수집이 하루를 넘기지 않게**: `collect.py --youtube-only` 는 시작 4시간이 지나거나 날짜가 바뀌면 남은 채널은 목록만 살리고 다음 회차로 넘겨요. 전체 기간 YouTube 도 2시간 상한. (12/10 수집이 맥 잠듦으로 4일을 끌어 catchup 잠금 때문에 12/11~13 수집이 못 돈 일 · 빠진 날은 구멍으로 둠)
- **살살 모드 `ig_gentle.on`**(12/14 · Meta 막힘이 풀린 뒤): 첫 줄 날짜까지 Instagram 은 계정 수집만(한 회차 45곳 · 사용률 80% 넘으면 멈춤) · 해시태그 · 전체 기간 IG · 추가 확인(ig_mysave · ig_ref)은 쉼. 날짜가 지나면 저절로 평소대로. 12/14 첫 회차는 31곳 만에 사용률 86% 로 멈춤 → 12/15 까지 둠.

- **숫자 신뢰(12/14 · 총괄 · 사용자 승인)**: ① 레이더 후보에 화면 TOP · 추천 영상을 나이와 상관없이 늘 넣음(`vph.pinned()` · 추천 · 이번 달 TOP · 채널별 추천 · 키워드 month_youtube · 1,500까지 · 한 칸 ≤30단위 · search.list 0) ② TikTok 오후 칸(14:40) 끝에 추천 · 이번 달 TOP 위 60 · 키워드 month_tiktok 7일 안 영상을 한 번 더 읽음(`tt_reread.afternoon` · 120개까지 · 5~9초 쉼 · 막힘 2번이면 멈춤 · vph_obs 에 바로) → 같은 날 두 기록 ③ 줄 칸 `vph_h`(지금 시간당이 몇 시간 사이 값인지). IG 는 게시물 하나만 다시 읽는 무료 길이 없어(Graph 는 계정 단위) 하루 1번 · 24시간 차이로만.

- **키 없는 받기 창(12/14 · 총괄 · 비서가 키 파일을 읽지 않게)**: `tt_tags.py open-alltime` 이 1시간 창을 열면(12/14 총괄 승인 · 3시간 → 1시간 · 모자라면 다시 열기) `/api/tt_ingest` 가 key 칸 없는 폼을 받아요(전체 기간 묶음만 · 이 맥 직접 · Origin www.tiktok.com · 크기 · 하루 5,000줄은 그대로). 남는 위험: 창이 열린 1시간 동안 이 맥 브라우저의 www.tiktok.com 페이지 스크립트가 전체 기간 줄을 보낼 수 있음(자료 오염만 · 읽기 · 지우기 없음 · 큰 쪽 숫자만 남김). 다 보내면 `close-alltime` 으로 바로 닫음. tags 로 넓히는 것은 보류(총괄 12/14).

- **놓친 큰 영상 → 전체 기간 · 추천 후보(12/14 · 총괄 · 사용자 지적 MYTHRA dqCGNrQ6N_o 1.14억)**:
  - ① `alltime.recall_pull`(YouTube 전체 기간 회차 앞): 총괄 `ops_check/기록/recall_*.json`(7일) `auto.missing` 의 YouTube 영상 + `RECALL_EXTRA` 중 at_videos 에 없는 것을 videos.list(50개 1단위)로 바로 넣어요. madeForKids 는 빼요. 1억 넘는 영상의 채널은 깊게 읽기(prio 2 · 'recall' · 하루 5곳)로 올려요. 비용은 전체 기간 몫(하루 1,500) 안이고 search.list 0.
  - ② 내보내기에 YouTube 롱폼(3분 넘음) 위 500 · 연도마다 위 200, 연도 전체 위 300 을 더했어요. 쇼츠에 밀려 큰 롱폼이 빠지지 않게 했어요(MYTHRA 가 2026 201위로 빠졌음 · 1,194 → 1,885줄).
  - ③ `suggest.recall_items` → `market_ext/candidates/recall_날짜.json`(source `recall_miss`): 그 채널을 추천 후보로 넣어요. 점수는 + log(그 영상 조회수)×0.8, 사용자가 짚은 영상이면 +3 이에요.
- **tt_reread 못 보는 영상 빼기(12/14 · 총괄 승인)**: '지역에서 못 봄(IP blocked from accessing this post) · 나이 확인 글 · 지워짐 · 비공개'인 영상은 `data/tt_reread_skip.json`({번호: {why, at}})에 적어요. 다음 날부터는 그 영상을 빼고 다음 순위로 50개를 채워요. 30일 지나면 줄을 지우고 다시 시도해요. 첫 되짚기로 16개(지역 9 · 지움 5 · 나이 2)를 뺐어요.
- **레이더 늘 따라가기 ⑤(12/14 · 발전 순환)**: `vph.pinned()` 에 전체 기간 TOP YouTube 위 300 을 더했어요(710 → 999개). 한 칸 +6단위 · 하루 +18단위 · 레이더 상한 300 안이고 search.list 0 이에요. 전체 기간 위 300 중 지금 시간당이 있는 줄은 11개였어요. 12/15 아침 회차 뒤에는 대부분 채워질 거예요.
- **게임 IP 채널 7곳 추가(12/14 · 총괄 승인 · source recall_ip)**: 표본이 0건인 큰 게임(Free Fire · Mobile Legends · HSR · ZZZ · Fortnite · VALORANT)의 채널을 추적에 넣었어요. 우리 at_videos 에서 그 IP 영상의 조회수 · 개수 순으로 골랐고, search.list 는 0 이에요. 목록은 `data/recall_ip_channels.json`, channels.txt 의 `source: recall_ip` 메모 아래에 있어요(성과가 없으면 그 묶음을 지움 · 백업 `logs/channels.backup_2026-12-14_before_recall_ip.txt`). 매일 수집은 약 +25~35단위예요. `alltime.sync_tracked` 는 받기로만 알던 채널(prio 3 · done 1)이 추적이 되면 처음부터 깊게 읽어요(done 0).
- **12/14 저녁 묶음(총괄 승인)**:
  - ① tt_reread 순서를 대시보드 기준으로 바꿨어요. 최신 vosscore 주간 위 20 + buzzlytics 위 20 합집합(조회수 큰 순 · 최대 40 · 대시보드 30줄을 다 덮음)을 먼저 읽고, 그다음 월간 · 나머지로 50까지 채워요. 08:40 칸은 오늘 vosscore 파일이 있을 때만 돌고, 없으면 14:40 칸에서 돌아요(비서 09:00 읽기 전이라 어제 파일로 읽던 문제).
  - ② `alltime.recall_pull_tt`: 총괄 recall `other_platforms.tiktok.missing_ids`(+ view_missing)를 yt-dlp(`@/video/번호` · 하루 20 · 5~9초 · 막힘 2번 멈춤)로 읽어 at_videos(src recall)에 넣어요. 작성자는 recall 후보 파일에 TikTok 줄로 들어가요. 첫 실행에서 3/3개 넣었어요.
  - ③ IG 전체 기간은 하루 10계정이에요(IG_DAILY 20 → 10 · 살살 모드가 끝난 12/16부터 저절로).
  - ④ IG 같은 날 두 번째 기록은 추가 호출 없이는 안 돼요. 12:50 · 16:50 회차는 오늘 이미 읽은 계정을 다시 부르지 않아요(ig_media_daily 는 하루 한 줄 · 덮어쓸 때는 트리거로 vph_obs 에 감).
- **IG 16:50 두 번째 읽기(12/14 총괄 승인 · 12/16부터)**: `collect.ig_second_read`. 16시 뒤 IG 칸에서 하루 1번 돌아요. 오늘 이미 읽은 지 3시간 넘은 추천 · 이번 달 TOP IG 계정 위 15곳을 force 로 다시 읽어요. 그 칸의 다른 읽기와 합쳐 60회를 넘지 않게 줄여요. 살살 · 쉼 모드에서는 돌지 않아요. ig_media_daily 덮어쓰기 트리거가 vph_obs 에 두 번째 기록을 남겨요 → IG 지금 시간당. 하루 표시는 `logs/ig_second.day` 예요.
- **tt_reread 튼튼하게(12/14 저녁)**: 인터넷 끊김(curl 6 · 28 등 · `NET_RE`)은 막힘으로 세지 않아요. 3번 연달아 나면 멈춰요. 같은 날 다시 돌려도 이번에 못 읽은 영상은 앞서 읽은 값을 남겨요(실패로 덮어쓰지 않음). 첫 대상은 대시보드 `_tt_outside` 처럼 조회수 큰 순 합집합(최대 40)이에요.
- **ig_reread(12/15 총괄 승인 · 12/16부터)**: `ig_reread.py`. 바깥 IG 위 30줄(대시보드 `_ig_outside` 기준)을 그 계정의 business_discovery(최근 50개 · 계정당 1회)로 읽어요. IG 12:50 칸(12~16시)에서 하루 1번 · 최대 30회예요. 그 칸의 다른 읽기와 합쳐 60회를 넘지 않아요. 한도 · 막힘 · 열쇠 · 인터넷 문제가 나면 그날 멈춰요. 개인 · 비공개 계정은 건너뛰어요. 결과는 `market_ext/ig_reread_날짜.json` 이고, 형식은 `자료형식_data_market.md` 에 있어요. 호출 없이 대상만 보려면 `python3 ig_reread.py --targets`.
- **영상 추적 학습 A · 장면 분석(12/15 · 사용자 결정 · 총괄 승인 · 비용 0)**: `scene_ai.py`. 이번 달 TOP(YouTube · TikTok) 중 평소의 3배 이상 먼저 · 두 플랫폼 번갈아 하루 10개(실패도 셈). yt-dlp 가장 작은 화질(25MB · 로그인 · 쿠키 없음) → 장면 5장(표지 · 0.7초 · 1.8초 · 가운데 · 끝 · 긴 변 512 · 맥 `data/scene/` 에만) → 영상은 바로 지움 → 맥 claude -p(haiku · Read 도구만 · 장면 폴더 안) → 표 `video_ai`(한 줄 · 꼬리표 · 인물 · 글자 · 컷 수 · 훅 · 프레임별 근거 · src A). TikTok 막힘(403 · 캡차 · 로그인)이면 그날 TikTok 멈춤. 14:40 TikTok 칸 끝에서 돌아요. 손으로: `python3 scene_ai.py --url <주소>` · `--targets`. B(Gemini)는 키가 생긴 뒤.
- **영상 내용 분석 B · 대체 C(12/15 · 사용자 지시 · 총괄)**: 같은 `scene_ai.py` 에서 장면을 뽑은 뒤 바깥 공개 영상(우리 팀 `own` 제외)은 Gemini 무료(루트 `.env` `GEMINI_API_KEY` · 프로젝트 Default Gemini Project · 결제 없음 · 무료 등급)로 '줄거리 · 소재/IP · 말 요약(번역) · 첫 3초 · 꼬리표 · 왜 먹혔을지(추정)'를 받아요. 상한: 3.8 Flash 하루 6(무료 20의 30%) → 3.5 Flash Lite 하루 10(무료 500) · 합계 10 · 태평양 날짜 · 호출 사이 15초 · 429 이면 그날 멈춤(`logs/gemini_stop.day`) · `gemini.off` 를 만들면 B 끔. TikTok 은 작은 영상 파일(15MB 까지 · 바로 지움) · YouTube 는 공개 주소만. 키는 `scrub()` 로 가림. B 가 안 되면 C = 맥 claude -p 가 장면 + 제목 · 설명 · 해시태그로 소재만(말은 '모름'). 결과는 `video_ai`(src B · C).
- **영상 학습 순환 1단계(12/15 · 사용자 승인 · 총괄)**: ① YouTube 구독 채널(channels.txt 맨 위 ~ '# TikTok' 앞 · 우리 팀 빼고 234곳)을 취향 지문에 넣음 — 그 채널 영상 태그(채널 수 × 0.4) + 계정 몫 0.3(`taste.py` `YT_SUB_TAG_W` · `YT_SUB_ACC` · 반영 전 지문 백업 `logs/taste_profile.before_ytsubs_2026-12-15.json`). ② 레퍼런스 영상: 화면 '채널 넣기' 칸에 영상 주소를 넣으면 '레퍼런스로 넣기' + 메모(왜 레퍼런스인지 · 200자) → `POST /api/ref`(로그인 뒤) → 표 `video_seed` → 뒤에서 `scene_ai.py --refs`(하루 10 상한 안 · 레퍼런스 먼저) → 화면 '🎬 레퍼런스 영상'에 내 메모 ↔ AI 분석 나란히. ③ 내용 분석에 제목 · 설명 · 해시태그(YouTube 는 댓글 위 8개도) · 다른 레퍼런스 메모(정답 예시 3개 · 지금 영상 것은 뺌)를 넘기고 '장르 · 만든 의도'를 따로 받음. ④ 화면 분석(A)은 소재를 단정하지 않고 연출만. ⑤ 카드(영감 피드 · 이번 달 TOP · 넓게 모음)에 '🎬 AI 분석' 한 줄(마우스를 올리면 의도 · 소재 · 말 · 추정). 우리 팀 영상은 info 의 채널로 다시 확인해 Gemini 로 안 보냄(모르면 팀으로 봄).
- **YouTube 좋아요 · 저장 목록(12/15 · 사용자 지시 · 총괄)**: 팀 YouTube 계정의 좋아요(LL · 1,701개 읽힘 · 우리 팀 531개 = our_style 만) · 나중에 볼(WL 15) · 만든 재생목록(단편 애니메이션 38 · 로블록스 32(전부 우리 팀 GH'S) · 재밌는 영상 12 · cute 6 · 저작권확인필요 4 · 음악 목록 8개 322곡)을 내장 브라우저로 화면에서 읽어(API 0 · 읽기 전용) `data/yt_saved/*_날짜.txt` → `python3 -B yt_saved.py 파일…` → 표 `yt_saved`(지우지 않음). 바깥 영상은 레퍼런스 표 `video_seed`(src yt_like · yt_list:이름 · status saved = 분석 줄 안 기다림) 1,209개. 음악 목록은 레퍼런스에 안 넣고 표에만. 취향 지문: 좋아요 채널(추적 중 146곳) 계정 몫 0.4(2개↑ 0.5)를 구독 0.3 과 더해 0.6 상한 · 좋아요 영상 제목 태그(채널 수 × 0.6)(`taste.py` `YT_LIKE_*` · 백업 `logs/taste_profile.before_ytlikes_2026-12-15.json`). 다시 읽기는 같은 방법으로 파일을 새로 만들어 넣으면 됨(같은 영상은 덮어씀).
- **내 계정 목록 주 1회(12/15 · 사용자 승인 · 비서2 수요일 9시 · 형식 `market_ext/my_lists_읽는법.md`)**: `my_lists.py` 가 `market_ext/my_lists_(base_)날짜.json` 새 파일만 받음(표 `my_lists_files` · 이름 · mtime 같으면 다시 안 함 · 없으면 건너뜀). YouTube 좋아요 · WL · 재생목록 → `yt_saved` · 레퍼런스, 새 구독 · TikTok 팔로잉 · 좋아요 · 즐겨찾기 · IG 팔로잉 → 표 `my_follow` → 취향 계정 몫(팔로잉 0.6 · 좋아요 0.75/2개↑ 0.9 · 즐겨찾기 0.9 · YouTube 새 구독 0.3(추적 중인 곳만)) · TikTok 좋아요 · 즐겨찾기 영상은 레퍼런스(saved). 입구: 서버 파일 감시(90초 · WATCH_RE) + 보고서 다시 만들 때(analyze.build). 우리 팀(@ghs_korea · ghs.contents2026 · GH'S 3채널)은 빼요. **IG 첫 회차 전체(`my_lists_base_*` 의 팔로잉)는 개인 계정 지인 위주라 기록만(kind `base` · 취향 무게 0 · 12/16 · 158곳 중 아는 창작자 0곳)** — 무게는 그 뒤 새 팔로잉(`following_new`)만.
- **추천 후보 ④ 팀 YouTube 좋아요(12/15 · 총괄 진행)**: `suggest.likes_items` → `market_ext/candidates/tracker_likes_날짜.json` · 좋아요 · 저장 2개↑ · 추적 안 함 · 제목에 우리 분야 말(취향 위 태그 · IP · 흔한 말 love · cute 등 빼고) 또는 ★1↑ → 후보로만(저절로 안 넣음) · 점수 +0.5/좋아요(최대 +3). 12/15: 23곳 중 5곳이 화면 위 35 안.
- **좋아요 레퍼런스 장면 분석(12/15 · 총괄 진행)**: `scene_ai.targets` 가 하루 분석(10개 상한) 안에서 좋아요 · 즐겨찾기 레퍼런스 2개(`SAVED_PER_DAY`)를 섞어요 — TikTok 좋아요 · 즐겨찾기(my_lists) 먼저, 없으면 YouTube 좋아요. 우리 팀 영상은 넣을 때 빼고(@ghs_korea · GH'S 3채널) 분석 때 채널로 한 번 더 확인해 Gemini 로 안 보내요.
- **영상 주소도 🏠 학습 칸에서(12/15 · 사용자 지시)**: `POST /api/learn_from_site` 가 영상 주소(YouTube watch · shorts · youtu.be · TikTok /video/)면 채널 학습 대신 레퍼런스(`scene_ai.add_ref` · memo 선택)로 넣고 `{ok, kind:"ref", state:"wait", msg}` 를 돌려줘요(Bearer · 두 출처 그대로 · 보안 점검 통과). 대시보드 화면(static/guide.html) 쪽 고침은 대시보드 세션 몫.
- **시청자 반응 · 분석 시간 줄이기(12/15 · 사용자 승인)**: YouTube 댓글 위 20개(좋아요 순 · yt-dlp · 3~5초 · 받기와 같은 때) → 맥 claude -p 번역 · 반응 한 줄 · 대표 댓글 · 자주 나온 소재(video_ai src R · 원문은 맥 DB 에만 · 보고서엔 요약만). TikTok 은 yt-dlp 가 로그인 없이 댓글을 못 읽어 댓글 없이. 바깥 영상은 댓글 8개를 내용 분석(B/C) 참고로. 화면 분석 A · 번역은 내용 분석과 동시에. Gemini 는 3.5 Flash Lite + 화면 해상도 낮춤 + 답 1500 토큰 상한 + 60초 넘으면 C · 호출 간격 5초. 영상당 110~225초 → 19~25초(시험 영상 · 단계별 초는 video_ai A 의 detail.t · logs/scene_ai.log).
- **음악 팀용 재생목록 파일(12/15 · 총괄 승인)**: `data/taste_playlists.json`(맥 안 · 외부 업로드 금지) — analyze.py 가 하루 1번 `yt_saved.write_playlists` 로 확인해 곡 목록이 바뀐 날만 새로 써요(형식 video_id · title · channel · playlist · kind · added_at · 맨 위 updated). 새 곡은 주 1회 my_lists 수요일 회차 `youtube.playlists_new` 의 `list`(재생목록 이름 · '노래' 같은 음악 종류면 '음악:종류'로) 로 들어와요.
- **TikTok 시청자 반응(12/15 · 사용자 허락)**: 맥에서만 TikTok 공개 댓글 목록(댓글 분석 도구와 같은 공개 주소 · 로그인 · 쿠키 · 계정 없음 · 영상당 요청 1번 · 좋아요 순 20개 · 요청 사이 5초 이상)을 읽어요. 403 · 429 · 캡차 · 로그인 화면이면 `logs/tt_comments_stop.day` 에 그날을 적고 멈춰요(우회 · 재시도 없음). 끄기: `tt_comments.off` 파일을 만들면 돼요. 원문은 맥 DB 에만 있어요.
- **대시보드 TikTok 영상 숫자 매일 다시 읽기(12/15 · 사용자 승인 · `tt_refresh.py`)**: 08:40 TikTok 수집 회차 끝(놓치면 14:40)에 하루 1번. 루트 `data/trends.db`(읽기만)의 TikTok 영상 최근 두 날짜 · 최대 150개를 yt-dlp 로 숫자만 읽어요(영상 파일 X · 쿠키 · 로그인 X · 3~5초 쉼). 오늘 계정 추적이 이미 읽은 영상은 그 값을 다시 써요. 막힘 2번이면 그날 멈춤. 결과는 루트 `market_ext/tt_refresh_날짜.json`({date, read_at, videos:[{id, views, likes, comments, shares, read_at, views_prev, prev_read_at, vph}]} · 인터넷 끊김으로 덜 읽으면 다음 칸(14:40)이 남은 것만) → 키워드 세션이 data/market/ 으로 → 대시보드가 덮어써요. 끄기: `tt_refresh.off`.
- **막혔을 때 공통(12/16 · 총괄 · `market_ext/막혔을_때.md`)**: `blockflag.py`. TikTok(yt-dlp · 댓글 공개 주소) 429 는 재시도 없이, 403 · 캡차 · 'Sign in to confirm' 은 2번이면 `logs/tiktok_stop.day` → 그날 TikTok 수집 · 바깥 다시 읽기 · 대시보드 숫자 · 넓게 모으기 · 댓글 모두 쉼. Instagram Graph 한도(코드 4 · 17 · 32 · 613) · access blocked · 열쇠 만료(190)면 `logs/instagram_stop.day` → 그날 IG 호출 0. 막힌 날은 `logs/block_days.json` 에 적고 **3일 연달아** 또는 **열쇠 만료 · 무효**면 `market_ext/tracker_blocked_날짜.json` 의 `blocked` 칸에 한 줄 → 건강 검진 ㉗ 이 읽어 총괄에 ❓ 막힘. 못 읽은 것은 0 · 빈 값으로 덮지 않고 기존 자료 그대로.
- **놓친 영상 자동 보강 · 성장형(12/16 · 총괄 · 사용자 승인)**: `missed_fill.py`. 총괄 더블 체크 장부 `market_ext/double_check_missed.json` → ① 영상 채우기 `at_videos`(src `double_check` · YouTube videos.list 50개 1단위 · TikTok yt-dlp 하루 20 · IG 는 영상 하나씩 못 읽어 계정으로) ② 계정 자동 추가(목록 메모 '더블 체크 놓친 영상 · 자동 추가' · 플랫폼마다 하루 5 · 이 출처 100 · 목록 600 중 20 · TikTok 200/IG 150 중 10 은 사람 몫 · 여러 번 나온 · 조회 큰 계정 먼저 · 뉴스 · 정치(분류 25) · 성인 · 재업로드 모음 · 어린이용 · 우리 팀 · 한 번 다룬 계정 빼기 · IG 는 프로 계정만(확인 하루 5호출)) ③ 이미 추적 중인 계정이 놓친 영상은 까닭(fail · cycle · pages · window) 표 `dc_videos.cause` · pages 면 전체 기간 먼저 읽기(prio 0 · 하루 5) ④ 21일 동안 큰 영상(100만↑)을 먼저 잡은 적 0 이면 자동으로 뺌(모은 기록 그대로 · 메모를 사람이 바꾼 줄은 안 뺌) · 2번↑ 잡은 계정은 TikTok 먼저 읽기(`hot`). 숫자 `market_ext/double_check_fill.json`(총괄 점검). 입구: YouTube 08:45 칸 끝 · TikTok 칸(바깥 다시 읽기 다음) · IG 칸 끝. YouTube 이 일 하루 250단위 안(넣은 채널 추적 추정 2.5단위/곳 포함) · 공용 9,000 넘으면 쉼 · 막히면 blockflag. 표 `dc_videos` · `dc_accounts` · `dc_log`. 끄기 `missed_fill.off`(전체) · `missed_fill_<플랫폼>.off`(새 추가만).
- **레이더 · 아직 빠른 옛 영상 계속 읽기(12/16 · 총괄 · 사용자 '속도가 죽을 때까지')**: `vph.still_fast` — 올린 지 7일 넘은 YouTube 영상도 최근 2일 안에 읽었고 마지막 읽기와 1시간 넘게 앞선 읽기 사이 시간당 5만 이상이면 레이더 후보에 계속 넣어요(출처 `fast` · 7일 안 영상 바로 다음 순서). 속도가 떨어지면 저절로 빠져요. 첫 확인 52개 · 칸마다 약 +1단위 · 300 상한 그대로.
- **TikTok 숫자 다시 읽기 · 못 읽은 영상 기록(12/16 · 검사 직원 제안)**: `tt_refresh.py` 결과 파일에 `failed`(id · 까닭 종류) · `n_dropped_gone`. '지워짐 · 비공개'(status 10231 · Video not available · private) 날짜를 `data/tt_refresh_gone.json` 에 모아 사흘 연속이면 대상에서 빼요(영상 파일 없음 · 사진 글은 `data/tt_refresh_noformat.json` · 이레 연속이면 다시 읽기만 멈춤). 막힘(403 · 캡차 · 429) · 인터넷 끊김 · 영상 파일 없음(noformat)은 세지 않아요. 다시 읽히면 기록 지움 · 요청 수 · 예약 시각 그대로.
- **③ 우리 취향 '비슷한 추천'(12/16 · 총괄 · 사용자 승인 '3번까지 전부' · '인스타까지')**: `similar.py`. 보고서 만들 때(analyze.build) 맥에 이미 있는 인기 영상(YouTube 오늘 인기 `market_ext/today_youtube_*` · 월별 이번 달 · 대시보드 순위 trends.db · at_videos(보강 · 인기 탭 · 태그 · 공식 · 릴스) / TikTok 대시보드 영상 / 추천 피드 `market_ext/feed_recs_날짜.json`)에 ★ · 🎯 → ★2↑ 또는 🎯2↑ 만 recs 후보 풀(30일 · 추적 계정 · 우리 팀 빼고) → 기존 recs 점수로 같이 경쟁 · 줄에 `similar: true` · `similar_why`(짧은 한국어) · `similar_from`(입구). 해시태그 넓게 모음 줄도 문턱을 넘으면 같은 표시. 같은 계정 문턱 영상 2개↑(30일 · 표 `sim_seen`) → 후보 출처 `tracker_similar` → 기존 7일 시험(상한 그대로). 추천 피드 숫자: 맥 자료에서 채움 · TikTok 은 TikTok 칸에서 `fill_feed_tt`(문턱 넘은 줄만 · 하루 30 · yt-dlp · 막힌 날 쉼) · YouTube 는 YouTube 칸에서 `fill_feed_yt`(videos.list · 하루 30개 = 1단위 · 공용 합계 9,000 넘으면 안 함 · 묶음 이름 simfeed · 12/16 총괄) · 인스타 알고리즘 이식 효과: 보고서 만들 때 피드 instagram 줄 ★ 비율 → `../인스타_알고리즘이식/효과.csv`(날짜,계정,읽은 수,★1 이상,★2 이상 · 같은 날 · 계정은 갱신 · 맥에만) · 못 채우면 순위 X · 세기만. 보고서에는 `similar.n` 숫자만(풀 줄은 안 실음). 비용 0 · search.list 0 · Apify 0.
- **참고 영상에 Instagram 릴스(12/16 · 총괄 · 사용자 지시 '인스타그램도 영상/채널 들어갈 수 있게')**: `scene_ai.norm_url` 이 `instagram.com/(이름/)?reel|reels|p|tv/코드` 를 받아 `https://www.instagram.com/reel/코드/`(p · tv 는 그대로)로 맞춰요. YouTube · TikTok 참고 영상과 같은 흐름(하루 10개 · 장르 · 첫 3초 장면 · 공개 yt-dlp · 로그인 · 쿠키 없음 · 댓글은 안 읽음). 못 받으면 `video_seed.status='later'` + `note`(까닭) → 하루 한 번 다시 · 3일이면 fail. 올린 계정(`ig_uploader`): 프로 = 목록에 넣고 Meta 공식으로 바로 모음 · 개인 = 비서 읽기 목록(personal) · 우리 팀 · 이미 목록은 그대로 · 상태 `video_seed.uploader_state` → `refs()` 줄의 `uploader`(쉬운 말). 댓글을 못 읽었을 때 내용 분석이 '댓글 반응'을 지어낸 문장은 뺌(`_drop_comment_bits`). 팀 계정(ghs.contents2026)으로 새 화면 읽기를 만들지 않아요.
- **음악 레퍼런스(12/16 · 총괄 · 사용자 '음악 영상을 넣으면 음악 학습 위주로')**: 참고 영상이 음악이면(YouTube 분류 Music · '- Topic' 채널 · yt-dlp 곡 정보 track · MV · Official Audio · 가사 류 제목 · 화면 `kind_hint:"music"`) 장면 · 첫 3초 분석(하루 10개 몫)을 하지 않고 곡 정보만 `data/music_refs.json`(맥에만 · `[{title, artist, url, platform, video_id, added_at}]` · 같은 영상 · 같은 곡 + 가수는 한 번)에 더해요 → 음악 팀이 최우선 레퍼런스로 읽음. 판별은 `scene_ai.music_pass`(yt-dlp 정보만 · 무료 · 처음 한 번 기존 레퍼런스 되짚기) + 서버가 넣는 순간 바로 확인(YouTube · 20초 안). `video_seed.media` = music | video · 서버 답 `media` · `song` · `artist` · refs 줄 `media` · `song`('곡 — 가수'). 음악 영상의 채널 · 계정은 영상 취향 · 학습(IG 올린 계정 학습 포함)에 안 섞어요.

## 광고 추정 영상 빼기 (2026-12-16 · 사용자 지시 · `adflag.py`)
- 기준은 `youtube_monthly/server.py` `ad_suspect()` 한 곳을 읽어 씀(조회수 100만↑ + 좋아요 0.1% 미만 · 뉴스 생방송 · 아동용 예외).
- 빼는 곳: 이번 달 TOP(monthly · wide) · 전체 기간 TOP(alltime_export · 다음 영상으로 채움) · 시간당 레이더(vph_export · 다시 읽기 후보) · ③ 이번 달 추천 · 비슷한 추천(풀 · sim_seen 세기) · 채널 대표 영상(hits) · 영감 피드(화면이 ad_suspect 줄을 뺌) · 계정 후보(근거가 광고뿐이면 후보 안 만듦) · 7일 시험 · 더블 체크 자동 추가.
- 빼지 않는 것: 우리 팀 영상 · 사용자가 학습 칸 · 좋아요 · 재생목록으로 넣은 영상(video_seed). 원자료(DB · 파일)는 그대로.
- TikTok 은 적용(12/16 세어 봄 7줄 = Netflix · Pixar · PS5 홍보), Instagram 은 세기만(2줄 = 일반 크리에이터). 보고서 `ad_drop` 칸에 걸린 수 · 뺀 수.

## ③ 추천 순위 · 표본 늘리기 (2026-12-16 · 사용자 지시 · 총괄 전달)
- ③ 순위(analyze `_recs`): 우리 취향 ★2 이상만(30개가 안 되면 그만큼만) · 점수 = 50 × (조회수 백분위 + 시간당 백분위)/2 + 30 × (1 − 올린 지 일수/30) + 20 × 닮은 정도(★ 0.6 + 🎯 0.4) · 시간당 = 조회수 ÷ max(올린 뒤 시간, 6) · 한 채널 4개 · 줄마다 `score` · why = 조회수 · 시간당 · 올린 지 N일 · ★. 빌리 · 도우인도 같은 점수 순.
- TikTok 넓게 모음 새 입구(`tt_wide.sync_pool`): ★2 · 100만↑ 영상 계정 → 추천 피드 계정 → 더블 체크 장부 계정(12/8 뒤 새 후보 0 이라 8일 멈춰 있었음). 하루 새 계정 30곳 몫 · 429 · 캡차 멈춤 그대로.
- Instagram: 상한 150 → 200 시작 · 3일마다 +50 → 300(`igcap.py` · `data/ig_cap.json` · Meta 한도 오류가 난 날 바로 50 줄임 · 80% 멈춤은 그대로 = 다음 회차에 이어 읽기) · 목록 전체 상한은 IG 가 늘어난 만큼만 같이 늘림. 확인(ok)된 저장 계정을 하루 60곳씩 추적으로(`ig_ref.promote_more` · 우리 IP 말 → 저장 수 → 팔로워 순).
- 학습 칸 TikTok · YouTube 참고 영상(음악 제외)을 올린 계정 → 추적 목록에 자동 추가(`scene_ai.ref_uploader` · 하루 플랫폼별 5곳 · TikTok 은 넓게 모음 하루 몫에서 뺌 · YouTube 는 yt-dlp 정보로 채널 id · 공용 합계 9,000 넘으면 내일). 메모 '참고 영상을 올린 계정 · 자동(12/16)'.
