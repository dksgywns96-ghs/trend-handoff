#!/bin/bash
# 더블클릭: 월별 인기 영상 '한국어 설명' 자동 만들기 설치(맥 · 매일 10:10 · 비용 0)
# 1) 공통 비밀번호를 키체인에 한 번 넣어요(이 창에 직접 입력 · 화면 · 파일 · 로그에 남지 않음)
# 2) 매일 10:10(놓치면 맥이 켜질 때) explain_monthly.py 가 돌도록 launchd 에 등록해요
# 3) 지금 한 번 바로 돌려서 첫 설명을 만들어요(몇 분 걸려요)
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
echo "월별 인기 영상 · 한국어 설명 자동 만들기 설치"
echo
echo "공통 비밀번호를 넣어 주세요(같은 것을 두 번 물어요 · 글자가 보이지 않아요)."
/usr/bin/security add-generic-password -U -a youtube-monthly -s trend-youtube-monthly -w || { echo "키체인 저장 실패"; read -r -p "엔터를 누르면 닫혀요"; exit 1; }

PL="$HOME/Library/LaunchAgents/com.ghs.youtube-monthly-explain.plist"
cat > "$PL" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key><string>com.ghs.youtube-monthly-explain</string>
	<key>ProgramArguments</key>
	<array>
		<string>/opt/homebrew/bin/python3</string><string>-B</string>
		<string>$HERE/../ops_check/catchup.py</string>
		<string>--name</string><string>youtube-monthly-explain</string>
		<string>--slots</string><string>10:10</string>
		<string>--</string>
		<string>/opt/homebrew/bin/python3</string><string>-B</string>
		<string>$HERE/explain_monthly.py</string>
	</array>
	<key>RunAtLoad</key><true/>
	<key>StartInterval</key><integer>900</integer>
	<key>StartCalendarInterval</key><dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>10</integer></dict>
	<key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
	<key>StandardOutPath</key><string>/dev/null</string>
	<key>StandardErrorPath</key><string>$HOME/Library/Logs/youtube-monthly-explain.err.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)" "$PL" 2>/dev/null
launchctl bootstrap "gui/$(id -u)" "$PL" && echo "매일 10:10 자동 실행 등록 완료"
echo
echo "지금 한 번 돌려요(첫날은 설명이 많아 몇 분 걸려요)..."
/opt/homebrew/bin/python3 -B explain_monthly.py
echo
echo "끝났어요. 이 창은 닫아도 돼요."
read -r -p "엔터를 누르면 닫혀요"
