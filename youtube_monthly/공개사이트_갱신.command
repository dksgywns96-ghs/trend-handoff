#!/bin/bash
# 더블클릭: 공개 사이트를 지금 바로 갱신합니다(평소에는 GitHub가 매일 오후 5시 40분쯤 자동으로 해요).
# 공개된 데이터를 먼저 받아 이어서 만들고, 이 컴퓨터의 API 키로 하루 한도 안에서 채운 뒤 올립니다.
cd "$(dirname "$0")"
read -s -p "공개 사이트 비밀번호: " SITE_PASSWORD; echo; export SITE_PASSWORD
git -C site pull -q --rebase origin main || { echo "받아오기 실패"; exit 1; }
python3 build_site.py 6 || exit 1
cd site
git add -A
git -c user.name="youtube-monthly" -c user.email="noreply@users.noreply.github.com" commit -qm "데이터 갱신 $(date +%F)" || { echo "바뀐 내용이 없어요."; exit 0; }
git pull -q --rebase origin main && git push -q && echo "올렸어요. 1~2분 뒤 공개 사이트에 반영돼요."
