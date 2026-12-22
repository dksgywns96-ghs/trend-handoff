#!/bin/bash
# 더블클릭: 기준 채널 목록(ref_channels.json)을 사이트 비밀번호로 암호화해서 공개 저장소에 올려요.
# 유튜브 사용량은 쓰지 않아요(MAX_UNITS=0 · 목록을 새로 가져오지 않음). 평문 목록은 올리지 않아요.
cd "$(dirname "$0")"
[ -f ref_channels.json ] || { echo "ref_channels.json 이 없어요. 먼저 python3 ref_channels.py 를 실행해요."; exit 1; }
read -s -p "공개 사이트 비밀번호: " SITE_PASSWORD; echo; export SITE_PASSWORD
git -C site pull -q --rebase origin main || { echo "받아오기 실패"; exit 1; }
MAX_UNITS=0 python3 build_site.py 6 || exit 1
cd site
git add -A
git -c user.name="youtube-monthly" -c user.email="noreply@users.noreply.github.com" commit -qm "기준 채널 목록 갱신(암호화) $(date +%F)" || { echo "바뀐 내용이 없어요."; exit 0; }
git pull -q --rebase origin main && git push -q && echo "올렸어요. 이 창은 닫아도 돼요."
