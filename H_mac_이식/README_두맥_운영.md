# 두 맥 운영 안내 (GHS_mac + H_mac) — 총괄 · 2026-12-14

## 한 줄 요약
**GHS_mac = 메인(늘 켜 둠 · 자동 작업 · 서버 · 비밀 키 · 로그인 · 자료 전부).**
**H_mac = 서브(집 · 오후 9시~오전 1시). 기본은 'GHS_mac 의 원격 창' — 같은 폴더 · 같은 키 · 같은 세션 환경을 그대로 쓰고, 복사본은 만들지 않아요.**
→ 그래서 성능이 똑같고, 키가 한 곳에만 있고, 같은 수집이 두 번 도는 일이 없어요.

## 왜 '통째 복사'가 아니라 '원격 창'인가 (이식을 그렇게 한 까닭)
| 통째로 복사하면 | 원격 창으로 쓰면 |
|---|---|
| 자동 작업(launchd 17개) · 서버 3개가 두 맥에서 **같이** 돌아 Apify · YouTube 할당량 · 수집이 2배 | 자동 작업은 GHS_mac 한 곳 → 할당량 그대로 |
| `.env`(키 13개) · 쿠키가 두 곳에 → 새어 나갈 곳이 2배 | 키는 GHS_mac 에만. H_mac 에는 SSH 열쇠 하나뿐 |
| `account_tracker`(729MB 자료판) 가 두 곳에서 따로 자람 → 합칠 수 없음 | 자료판 한 개 |
| 브라우저 로그인(TikTok · IG · X)은 어차피 복사 불가 | 읽기는 GHS_mac 앱이 하니 상관없음 |
| 메모리 · 규칙 · 예약 작업이 맥마다 따로 → 세션이 다르게 행동 | 같은 `~/.claude` · CLAUDE.md 를 GHS_mac 에서 그대로 사용 |

## 두 맥 역할표
| | GHS_mac(메인) | H_mac(서브) |
|---|---|---|
| 켜 두기 | 항상(문제 있기 전까지) | 필요할 때 |
| launchd 자동 작업 · 서버(8780 · 8790 · 8792 · Funnel) | ✅ 여기만 | ❌ 안 켬(`~/.ghs_role`=sub 이면 `catchup.py` 가 스스로 건너뜀) |
| 앱 예약 작업(비서 읽기 · 검사 직원 · 아침 점검) | ✅ 여기만 | ❌ 만들지 않음 |
| 비밀 키 `.env` · `gemini_key.txt` · `groq_key.txt` | ✅ | ❌(원격 창 모드) / 보험 모드만 scp 사본 |
| Tailscale | 이름 `macbook-pro` 그대로(**바꾸면 다운로더 · 계정 추적 주소가 깨져요**) | 같은 계정으로 가입 |
| 개발 · 대화(Claude 앱) | 가능 | SSH 세션으로 GHS_mac 폴더에서 |

## 같은 계정으로 공통 대시보드 쓰기 (사용자 정보 12/14: 두 맥 모두 같은 Claude 계정 · 사이드바 '트렌드 분석 총괄' 묶음을 같이 씀)
확인한 사실(읽기만 · 설정은 안 바꿨어요):
- 이 총괄 세션은 **Remote Control 이 이미 켜져 있어요**(`remoteControlState: on`). 계정이 같으므로 H_mac 앱에서 이 세션 · 다른 세션을 **이어서 쓸 수 있는 길**이 열려 있어요. 세션은 계속 **GHS_mac 에서 돌고**(파일 · 키 · 자동 작업 · 로그인 전부 GHS_mac 것) H_mac 은 화면만 빌려 쓰는 거라 **성능이 똑같아요.**
- 앱 설정 `새 세션을 Remote Control 에 자동 연결`은 지금 **꺼짐(기본)** 이에요 — 새로 시작하는 세션은 저절로 연결되지 않아요(켜는 건 사용자 설정 · 제가 켜지 않아요).
- 그래서 **길이 둘**이에요:
  ① **Remote Control(기본 · 이어 쓰기)**: GHS_mac 의 기존 세션(총괄 · 비서 · 키워드 · 대시보드 등)을 H_mac 앱에서 이어 가기 — 세션 맥락 · 대화 기록이 그대로.
  ② **SSH(보조 · 새 세션)**: H_mac 에서 새로 시작할 때 '로컬'이 아니라 SSH 호스트 `ghs-mac` 로 시작 → GHS_mac 의 같은 폴더에서 일해요.
  ❗ H_mac 에서 '로컬 세션'을 새로 시작하면 **H_mac 자신의 폴더(사본)** 에서 돌아 GHS_mac 과 갈라져요 — 피해 주세요.
- **사용자 결정(12/14): 기본 = ① Remote Control, 예비 = ② SSH.** 이 계정은 동료들도 쓰지만 대시보드는 사용자만 써요. 사용자가 동료에게 접근하지 말아 달라고 부탁하기로 했어요(기술적으로 막는 길은 없고 약속에 기대는 방식). 그래서 **꼭 필요한 세션만** 켜요(총괄 우선). H_mac 은 같은 계정으로 Claude 앱 로그인만 하면 되고, 새 일은 총괄 세션에 말해 시켜요. SSH 스크립트는 Remote Control 이 안 될 때의 예비예요.
- **지켜볼 위험(꼭 확인):**
  a) **계정 공유 범위.** 예전에 '회사 공용 계정이라 같은 와이파이의 동료 맥북이 잡힌 적'이 있었어요. Remote Control 이 켜진 세션은 **같은 계정에 로그인한 모든 기기**에서 이어 갈 수 있어 — 동료가 이 계정을 쓰면 이 맥의 파일 · 키(명령 실행 권한)에 닿을 수 있어요. 이 계정을 **사용자 본인 두 맥만** 쓰는지 확인해 주세요(동료가 쓰면 Remote Control 을 쓰지 말고 SSH 길만).
  b) **사용량 한도가 하나로 합쳐져요.** 두 맥 · 예약 작업 · 세션이 같은 계정 한도를 써요(12/9~13 한도 초과 사고). 저녁에 H_mac 에서 길게 쓰면 다음 날 아침 예약 작업(비서 읽기 · 검사 직원)이 한도에 걸릴 수 있어요 → 저녁엔 무거운 일(대량 분석)을 피하고, 필요하면 모델 낮추기.
  c) **GHS_mac 이 깨어 있어야** Remote Control · SSH 둘 다 돼요(뚜껑 닫으면 잠들 수 있음 · 전원 연결 · 앱이 켜져 있어야 함). 사이드바가 두 맥에서 같게 보이는지는 집에서 처음 열 때 확인해야 해요(앱 버전에 따라 '다른 기기' 묶음으로 보일 수 있어요).
  d) 예약 작업 · 메모리 · 규칙(CLAUDE.md)은 맥마다 따로 저장돼요 — 세션이 GHS_mac 에서 돌면 그대로 GHS_mac 것을 써서 같아요. H_mac 의 로컬 앱에는 만들지 않아요.

## 집에 가서 할 일 — 기본(Remote Control · 약 3분)
1. H_mac 에서 Claude 앱에 **같은 계정으로 로그인**(비밀번호는 직접).
2. GHS_mac 앱 설정에서 '새 세션 Remote Control 자동 연결' 켜기(또는 필요한 세션만 세션 환경 칸의 스위치).
3. H_mac 앱 사이드바에서 총괄 세션을 열어 말을 걸기. 안 보이면 GHS_mac 이 깨어 있고 Claude 앱이 켜져 있는지 확인.
(아래 순서는 **예비(SSH) 길**이에요.)

## 예비(SSH) — 집에 가서 할 일 (순서 · 약 15분)
**GHS_mac(지금 이 맥) — 사용자 직접 1번**
1. 시스템 설정 → 일반 → 공유 → **원격 로그인 켜기**(관리자 비밀번호는 직접 입력). 허용 대상은 이 계정만.
   (이름 'GHS_mac' 은 **표시 이름 메모일 뿐 시스템 이름은 바꾸지 않아요.** 바꾸면 Tailscale 주소 `macbook-pro.tail7096fd.ts.net` 이 달라져 사이트 연결이 끊길 수 있어요 — 이미 `~/.ghs_role` 에 `main GHS_mac` 으로 기록해 두었어요.)

**H_mac(집 맥) — 이름 짓고**
2. H_mac 에서 이 폴더의 `h_mac_setup.sh` 를 받아 실행: GHS_mac 에서 AirDrop 으로 `H_mac_이식` 폴더를 보내면 가장 쉬워요(비밀값은 안 들어 있어요).
   `bash h_mac_setup.sh` → 도구 설치 → Tailscale 같은 계정 로그인(직접) → SSH 열쇠 생성 → 화면에 **공개 키 한 줄** 출력.
3. 그 한 줄을 GHS_mac 에서 `bash "~/Downloads/트렌드 분석/H_mac_이식/gm_authorize_h_mac.sh" "ssh-ed25519 … H_mac"` (원격으로 접속 중이면 그 자리에서 해도 돼요). 끝나면 H_mac 에서 Enter → `✅ GHS_mac 접속 성공`.
4. H_mac 의 Claude 앱 → 새 세션 → **다른 곳에서 실행(SSH)** → 호스트 `ghs-mac` → 폴더 `~/Downloads/트렌드 분석`. 이제 같은 규칙 · 키 · 자료로 작업돼요.

**보험(선택 · GHS_mac 이 고장일 때 대비)** — `bash h_mac_setup.sh --local`: 코드 저장소 4곳 clone + `.env` 등 scp(화면에 값 안 찍힘). 자동 작업은 켜지 않아요.

## 같이 쓸 때 지킬 것(충돌 방지)
- **자동 작업 · 서버 · 수집은 GHS_mac 한 곳.** H_mac 에서 launchd 를 켜거나 예약 작업을 새로 만들지 않아요.
- **자료판(tracker.db · market_ext · data/market)은 GHS_mac 에서만 씀**(한 쪽 쓰기). H_mac 은 읽기 · 화면 확인.
- **git:** 대시보드 저장소는 어느 맥에서든 `git pull --rebase` 뒤 push(`data/trends.db` 는 손대지 않기 — 기존 규칙).
- **로그인 · 약관 · 결제 · 비밀번호는 사용자 직접.** 비밀값(키 · 토큰 · 쿠키)은 채팅 · git · 로그에 안 올려요.
- **같은 Claude 계정 · Remote Control** → 아래 '같은 계정으로 공통 대시보드 쓰기' 절을 보세요(12/14 사용자 정보 반영 · 이 줄의 옛 설명은 고쳤어요).
- GHS_mac 이 꺼지거나 인터넷이 끊기면 원격 창도 안 열려요 → 그래서 GHS_mac 은 항상 켜 두기(전원 연결 · 잠자기 방지 — 이미 `caffeinate` 사용 중).

## 승격(GHS_mac 이 오래 고장일 때만 — 사용자 결정 뒤에)
1. H_mac 로컬 사본(보험 모드) 준비 + `account_tracker` · `data` 자료판을 GHS_mac 에서 rsync(`rsync -a ghs-mac:"~/Downloads/트렌드 분석/account_tracker/" …`) — 큰 파일이라 한 번 시간이 걸려요.
2. 그 맥에서 launchd plist 를 만들어 올림(경로의 `/Users/anhyojun` 를 그 맥 계정 경로로) · `~/.ghs_role` 을 `main H_mac` 으로 · 고장난 GHS_mac 의 `~/.ghs_role` 은 `sub` 로(되돌아와도 이중 실행 방지).
3. Tailscale Funnel 주소(`macbook-pro…`)는 그 맥으로 옮겨야 하므로 H_mac 의 Tailscale 이름을 옮겨 받는 작업이 필요(별도 계획 · 사용자 확인).
(이 절은 '계획만' — 지금은 실행하지 않아요.)

## 이식 점검표(총괄이 GHS_mac 에서 확인한 것)
- 코드: 저장소 4곳(`trend-dashboard` · `comment-analyzer` · `trend-keyword-rank` · `youtube-monthly`) — GitHub 에 있어 어디서든 clone 가능.
- git 에 없는 것(복사 필요 시): `.env`(YOUTUBE_API_KEY · APIFY_TOKEN · ACCESS_PATH · CLOUDFLARE_API_TOKEN/ACCOUNT_ID · IG_* · GEMINI_API_KEY) · `gemini_key.txt` · `groq_key.txt` · `account_tracker/`(729MB 자료판) · `market_ext/` · `data/` · `music_taste/` · `CLAUDE.md` · `작업현황판.md` · `~/.claude`(메모리 · 예약 작업 6개 · 스킬) · launchd plist 17개 · 브라우저 로그인(복사 불가 → 해당 맥에서 직접 로그인).
- 도구: python3 · git · gh · node · yt-dlp · ffmpeg · jq · tailscale (필요한 pip 패키지는 표준 몇 개뿐).
- 자동 작업 전부 `ops_check/catchup.py` 경유 → 서브 맥 가드 적용됨(12/14).
