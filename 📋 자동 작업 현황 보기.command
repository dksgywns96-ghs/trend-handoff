#!/bin/bash
# 자동 작업 현황을 새로 만들어 열어요.
cd "$(dirname "$0")" || exit 1
/opt/homebrew/bin/python3 -B ops_check/status_page.py >/dev/null && open "자동작업_현황.html"
