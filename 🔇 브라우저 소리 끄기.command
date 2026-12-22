#!/bin/bash
# 내장 브라우저(Claude · 비서 작업) 소리 스위치 · 두 번 누르면 바뀌어요(사용자 지시 2026-12-08)
cd "$(dirname "$0")"
printf '{\n  "mute": true,\n  "note": "내장 브라우저 소리(Claude · 비서 작업). true = 끔 · false = 켬. 바꾸는 법: 🔊 브라우저 소리 켜기.command / 🔇 브라우저 소리 끄기.command",\n  "changed": "%s"\n}\n' "$(date '+%Y-%m-%d %H:%M')" > 브라우저_소리.json
echo "브라우저 소리를 껐어요(🔇). Claude · 비서 작업의 소리가 들리지 않아요."
echo "이미 열려 있는 영상은 그 영상의 소리 버튼으로 바로 켜고 끌 수 있어요."
sleep 3
osascript -e 'tell application "Terminal" to close (every window whose name contains "브라우저 소리")' >/dev/null 2>&1 &
exit 0
