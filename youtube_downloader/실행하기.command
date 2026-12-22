#!/bin/bash
# 더블클릭하면 유튜브 다운로더 서버 상태를 확인하고 켭니다.
# 맥이 켜질 때 자동으로 켜지도록 등록돼 있으면 그 서버를 다시 켜고, 등록이 없을 때만 이 창에서 직접 켭니다.
# 이 창은 닫아도 돼요. 서버는 계속 돌아요. (8780 을 강제로 끄지 않아요)
cd "$(dirname "$0")"
LABEL="com.ghs.ytdl-server"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
TS="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
ADDR="https://macbook-pro.tail7096fd.ts.net"

echo "======================================"
echo " 유튜브 다운로더"
echo "======================================"

if [ -f "$PLIST" ]; then
  echo "자동 실행 등록이 되어 있어요. 서버를 다시 켭니다…"
  launchctl kickstart -k "gui/$(id -u)/$LABEL" 2>/dev/null || launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null
  sleep 3
  CODE=$(curl -s -o /dev/null -m 5 -w "%{http_code}" http://localhost:8780/)
  if [ "$CODE" = "000" ]; then
    echo "⚠️ 아직 켜지지 않았어요. 1분 뒤에 이 파일을 다시 실행해 주세요."
  else
    echo "✅ 서버 켜짐 (http://localhost:8780)"
  fi
  echo "어디서나: $ADDR"
  if [ ! -x "$TS" ]; then
    echo "⚠️ Tailscale 앱이 없어요. 밖에서 접속하려면 Tailscale 앱을 설치하고 로그인하세요."
  elif ! "$TS" status >/dev/null 2>&1; then
    echo "⚠️ Tailscale 이 꺼져 있어요. 메뉴 막대의 Tailscale 아이콘을 눌러 켜 주세요."
  fi
  echo ""
  echo "이 창은 닫아도 돼요. 서버는 맥이 켜지면 자동으로 켜져요."
  echo "======================================"
  exit 0
fi

echo "자동 실행 등록이 없어서 이 창에서 직접 켭니다."
echo "어디서나: $ADDR  (Tailscale 앱이 켜져 있어야 해요)"
echo "이 맥에서: http://localhost:8780"
echo "※ 이 창을 닫으면 서버가 꺼져요."
echo "======================================"
exec python3 -B server.py
