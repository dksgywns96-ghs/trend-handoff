#!/bin/bash
# 더블클릭: 매일 자동 갱신 설치
cd "$(dirname "$0")" || exit 1
/opt/homebrew/bin/python3 -B auto.py install
