#!/bin/bash
# 맥 자동 깨우기 설치 (트렌드 분석 총괄 · 2026-12-08 사용자 지시 '수집 시각 통일 + 맥 자동 깨우기')
# 한 번만 실행: sudo bash ops_check/wake_setup.sh
#  - 매일 08:35 깨우기(기본 · 오전 수집 08:40 전)
#  - 매일 12:55 깨우기(대안 · 13:00 대안 수집 전) — pmset 반복은 하나뿐이라 작은 시스템 작업이 매일 다음 날 것을 예약
# 되돌리기: sudo bash ops_check/wake_setup.sh off
set -e
if [ "$(id -u)" != "0" ]; then echo "sudo 로 실행해 주세요: sudo bash ops_check/wake_setup.sh"; exit 1; fi
PL=/Library/LaunchDaemons/com.ghs.wake-backup.plist

if [ "$1" = "off" ]; then
  pmset repeat cancel
  launchctl bootout system "$PL" 2>/dev/null || true
  rm -f "$PL"
  echo "깨우기를 모두 껐어요."; exit 0
fi

pmset repeat wakeorpoweron MTWRFSU 08:35:00

cat > "$PL" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.ghs.wake-backup</string>
  <key>ProgramArguments</key><array>
    <string>/bin/sh</string><string>-c</string>
    <string>t=$(date +%H%M); if [ "$t" -lt 1250 ]; then /usr/bin/pmset schedule wake "$(date +%m/%d/%y) 12:55:00"; fi; /usr/bin/pmset schedule wake "$(date -v+1d +%m/%d/%y) 12:55:00"; exit 0</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>0</integer><key>Minute</key><integer>5</integer></dict>
</dict></plist>
EOF
chown root:wheel "$PL"; chmod 644 "$PL"
launchctl bootout system "$PL" 2>/dev/null || true
launchctl bootstrap system "$PL"
sleep 1
echo "----- 설치 끝 · 예약된 깨우기 -----"
pmset -g sched | grep -E "wakeorpoweron|12:55" || pmset -g sched
echo "이 탭은 닫아도 돼요."
