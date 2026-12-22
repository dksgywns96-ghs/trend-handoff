#!/bin/bash
# 더블클릭하면 서버를 켜고 브라우저를 엽니다. 끄려면 이 창을 닫으세요.
cd "$(dirname "$0")"
lsof -ti tcp:8765 | xargs kill 2>/dev/null
(sleep 1; open "http://localhost:8765") &
exec python3 server.py
