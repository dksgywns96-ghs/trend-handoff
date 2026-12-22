#!/bin/bash
# 계정 추적 — 더블클릭하면: 수집(직접 넣은 채널 + 자동 추천 채널 + TikTok + Instagram) → 화면 서버(8790) 확인 → 브라우저로 열기
# 화면 서버는 launchd(com.ghs.account-tracker)가 맡아요: 맥 켜면 시작 · 멈추면 다시 켜짐. 여기서는 꺼져 있을 때만 깨워요.
cd "$(dirname "$0")" || exit 1
LABEL="com.ghs.account-tracker"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
echo "계정 추적 수집을 시작해요…"
/opt/homebrew/bin/python3 -B collect.py
status=$?
if [ -f "$PLIST" ]; then
  # 켜져 있으면 그대로 두고(학습 중인 일을 끊지 않게), 꺼져 있으면 launchd 로 깨워요
  launchctl kickstart "gui/$(id -u)/$LABEL" 2>/dev/null || launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null
  sleep 2
else
  # launchd 등록 전(다른 맥 등)에만 예전처럼 직접 띄워요
  if [ -z "$(lsof -tiTCP:8790 -sTCP:LISTEN 2>/dev/null)" ]; then
    nohup /opt/homebrew/bin/python3 -B server.py >/dev/null 2>&1 &
    sleep 1
  fi
fi
CODE=$(curl -s -o /dev/null -m 5 -w "%{http_code}" http://localhost:8790/)
[ "$CODE" = "000" ] && echo "화면 서버가 안 열려요. logs/server.*.log 를 확인해 주세요."
open "http://localhost:8790"
if [ $status -eq 0 ]; then
  echo "끝났어요. 이 창은 닫아도 돼요(화면 서버는 launchd 가 뒤에서 계속 켜 둬요)."
  echo "자동 추천은 페이지를 열 때마다 다시 계산돼요."
else
  echo "수집 중 문제가 있었어요. 위 메시지를 확인해 주세요(기존 기록은 그대로예요)."
fi
