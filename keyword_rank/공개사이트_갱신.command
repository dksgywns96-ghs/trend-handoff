#!/bin/bash
# 더블클릭: 새로 수집 → 비밀번호로 암호화 → GitHub Pages 공개 링크 갱신
cd "$(dirname "$0")" || exit 1
REPO="trend-keyword-rank"

read -r -s -p "사이트 비밀번호 (10자 이상): " SITE_PASSWORD; echo
read -r -s -p "한 번 더: " AGAIN; echo
[ "$SITE_PASSWORD" = "$AGAIN" ] || { echo "두 비밀번호가 달라요."; exit 1; }
[ ${#SITE_PASSWORD} -ge 10 ] || { echo "10자 이상으로 정해주세요."; exit 1; }
export SITE_PASSWORD

read -r -p "지금 새로 수집할까요? Apify 무료 크레딧만 사용해요 (y/N): " YN
if [ "$YN" = "y" ]; then
  python3 collect.py || echo "수집에 실패해서 기존 기록으로 진행해요."
fi
node build.mjs || exit 1
unset SITE_PASSWORD AGAIN

OWNER=$(gh api user -q .login) || { echo "먼저 터미널에서 gh auth login 을 해주세요."; exit 1; }
cd site || exit 1
[ -d .git ] || git init -q -b main
git add -A
git -c user.name="$OWNER" -c user.email="$OWNER@users.noreply.github.com" commit -qm "데이터 갱신 $(date +%F_%H:%M)" || echo "바뀐 내용이 없어요."

if ! git remote get-url origin >/dev/null 2>&1; then
  read -r -p "GitHub에 공개 저장소 $OWNER/$REPO 를 새로 만들까요? (y/N): " OK
  [ "$OK" = "y" ] || { echo "공개하지 않고 끝냈어요."; exit 0; }
  gh repo create "$REPO" --public --source=. --remote=origin || exit 1
fi
gh auth setup-git
git push -q -u origin main || exit 1
gh api "repos/$OWNER/$REPO/pages" >/dev/null 2>&1 ||
  gh api "repos/$OWNER/$REPO/pages" -f 'source[branch]=main' -f 'source[path]=/' >/dev/null || exit 1
echo
echo "공개 링크: https://$OWNER.github.io/$REPO/   (1~2분 뒤 반영)"
