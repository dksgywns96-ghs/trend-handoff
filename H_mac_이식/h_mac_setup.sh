#!/bin/bash
# H_mac(서브 맥)에서 실행 · 2026-12-14 총괄 작성 · 비밀값을 화면에 찍지 않아요 · 단계마다 물어봐요
# 쓰는 법:  bash h_mac_setup.sh            (기본: 원격 창 모드 = GHS_mac 에 접속해서 쓰기 · 복사본 없음)
#           bash h_mac_setup.sh --local    (추가: 보험용 로컬 사본까지 · GHS_mac 이 고장일 때 대비)
set -e
GM_HOST="${GM_HOST:-macbook-pro}"      # GHS_mac 의 Tailscale 이름(바꾸지 않기 · 주소가 깨져요)
GM_USER="${GM_USER:-anhyojun}"         # GHS_mac 의 맥 계정 이름
ask() { read -r -p "$1 [y/N] " a; [[ "$a" == y* || "$a" == Y* ]]; }

echo "== 1. 이 맥을 서브 맥으로 표시"
echo "sub H_mac" > ~/.ghs_role && echo "  ~/.ghs_role = sub (자동 작업 · 수집은 하지 않아요)"

echo "== 2. 도구 설치(Homebrew)"
if ! command -v brew >/dev/null; then echo "  Homebrew 가 없어요 → https://brew.sh 안내대로 먼저 설치(관리자 비밀번호는 직접)"; exit 1; fi
ask "  git gh python node yt-dlp ffmpeg jq 를 설치할까요?" && brew install git gh python node yt-dlp ffmpeg jq
ask "  Tailscale 앱을 설치할까요?(이미 있으면 n)" && brew install --cask tailscale

echo "== 3. Tailscale 같은 계정으로 로그인(직접) 후 GHS_mac 보이는지 확인"
echo "  Tailscale 앱 열기 → 같은 계정으로 로그인(비밀번호는 직접). 끝나면 Enter"; read -r _
/usr/local/bin/tailscale status 2>/dev/null | grep -i "$GM_HOST" || echo "  ⚠️ $GM_HOST 가 안 보여요(같은 계정인지 확인)"

echo "== 4. SSH 열쇠 만들고 접속 설정"
mkdir -p ~/.ssh && chmod 700 ~/.ssh
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -t ed25519 -N "" -C "H_mac" -f ~/.ssh/id_ed25519
grep -q "Host ghs-mac" ~/.ssh/config 2>/dev/null || cat >> ~/.ssh/config <<CFG
Host ghs-mac
  HostName $GM_HOST
  User $GM_USER
  ServerAliveInterval 30
  ServerAliveCountMax 4
CFG
chmod 600 ~/.ssh/config
echo
echo "  ▶ 아래 한 줄(공개 키)을 GHS_mac 에서  bash ~/Downloads/트렌드\ 분석/H_mac_이식/gm_authorize_h_mac.sh \"…한 줄…\"  로 넣어 주세요:"
cat ~/.ssh/id_ed25519.pub
echo "  넣었으면 Enter"; read -r _
ssh -o BatchMode=yes -o ConnectTimeout=10 ghs-mac 'echo "✅ GHS_mac 접속 성공: $(hostname)"' || { echo "⚠️ 접속 실패 → GHS_mac 의 '원격 로그인' 켜짐 · 공개 키 허용 확인"; exit 1; }

echo "== 5. 원격 창 모드 확인(GHS_mac 의 폴더 · 서버 보임?)"
ssh ghs-mac 'ls "$HOME/Downloads/트렌드 분석" | head -5; curl -s -o /dev/null -w "다운로더 8780 → %{http_code}\n" http://127.0.0.1:8780/ || true'
echo "  이제 Claude 앱 → 새 세션 → '다른 곳에서 실행(SSH)' → 호스트 ghs-mac → 폴더 ~/Downloads/트렌드 분석"
echo "  (키 · 자동 작업 · 로그인은 모두 GHS_mac 것을 그대로 써요 = 같은 성능)"

if [ "$1" == "--local" ]; then
  echo "== 6. (보험) 로컬 사본: 코드 4곳 clone + 비밀값은 scp 로(암호화된 길 · 화면에 안 찍음)"
  ask "  진행할까요?" || exit 0
  D="$HOME/Downloads/트렌드 분석"; mkdir -p "$D"
  gh auth status >/dev/null 2>&1 || { echo "  gh 로그인 필요 → 'gh auth login'(직접)"; exit 1; }
  [ -d "$D/.git" ] || gh repo clone dksgywns96-ghs/trend-dashboard "$D"
  [ -d "$D/tiktok_tool/.git" ] || gh repo clone dksgywns96-ghs/comment-analyzer "$D/tiktok_tool"
  mkdir -p "$D/keyword_rank/site" "$D/youtube_monthly/site"
  [ -d "$D/keyword_rank/site/.git" ] || gh repo clone dksgywns96-ghs/trend-keyword-rank "$D/keyword_rank/site"
  [ -d "$D/youtube_monthly/site/.git" ] || gh repo clone dksgywns96-ghs/youtube-monthly "$D/youtube_monthly/site"
  echo "  비밀값 · 규칙 파일 가져오기(scp):"
  for f in .env gemini_key.txt groq_key.txt CLAUDE.md 작업현황판.md; do
    scp -q "ghs-mac:~/Downloads/트렌드 분석/$f" "$D/$f" 2>/dev/null && chmod 600 "$D/$f" && echo "   ✓ $f" || echo "   - $f (없음)"
  done
  echo "  (큰 자료 폴더 data · account_tracker · market_ext 는 평소엔 가져오지 않아요 — 필요할 때 README 의 '승격' 절)"
  echo "  ⚠️ 이 로컬 사본에서는 launchd 자동 작업 · 서버를 켜지 않아요(~/.ghs_role = sub)"
fi
echo "끝. 해제하려면: rm ~/.ghs_role(권장 안 함) · SSH 키 끊기: GHS_mac 의 ~/.ssh/authorized_keys 에서 H_mac 줄 삭제"
