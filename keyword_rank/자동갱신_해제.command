#!/bin/bash
# 더블클릭: 자동 갱신 해제
cd "$(dirname "$0")" || exit 1
/opt/homebrew/bin/python3 -B auto.py uninstall
