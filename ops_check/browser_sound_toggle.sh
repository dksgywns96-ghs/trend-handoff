#!/bin/bash
# 내장 브라우저(Claude · 비서 작업) 소리 켜기 ↔ 끄기 번갈아 바꾸기 · 단축키 ⌃⌥⌘M(빠른 동작 '브라우저 소리 켜기·끄기') · 2026-12-08
F="$HOME/Downloads/트렌드 분석/브라우저_소리.json"
if grep -q '"mute": *false' "$F" 2>/dev/null; then NEW=true; MSG="🔇 브라우저 소리 꺼짐"; SUB="Claude · 비서 작업의 소리가 들리지 않아요"
else NEW=false; MSG="🔊 브라우저 소리 켜짐"; SUB="새로 여는 페이지부터 소리가 나요"; fi
printf '{\n  "mute": %s,\n  "note": "내장 브라우저 소리(Claude · 비서 작업). true = 끔 · false = 켬. 바꾸는 법: 단축키 ⌃⌥⌘M 또는 🔊/🔇 브라우저 소리 켜기/끄기.command",\n  "changed": "%s"\n}\n' "$NEW" "$(date '+%Y-%m-%d %H:%M')" > "$F"
/usr/bin/osascript -e "display notification \"$SUB\" with title \"$MSG\"" >/dev/null 2>&1
exit 0
