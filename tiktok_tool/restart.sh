#!/bin/bash
# 8000번 포트의 기존 서버를 끄고 새로 실행합니다.
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
pids=$(lsof -ti :"$PORT")
[ -n "$pids" ] && kill $pids && sleep 1
exec python3 server.py
