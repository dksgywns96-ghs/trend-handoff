#!/usr/bin/env python3
"""클립보드의 Apify 토큰을 ../.env 에 저장한다. 토큰 값은 화면에 출력하지 않는다."""
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

env = Path(__file__).resolve().parent.parent / ".env"
token = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
if not re.fullmatch(r"apify_api_[A-Za-z0-9]{20,}", token):
    sys.exit(f"저장하지 않았어요. 클립보드에 전체 토큰이 없어요(길이 {len(token)}, 줄임표 포함: {'...' in token or '…' in token}).")
lines = env.read_text(encoding="utf-8").splitlines()
lines = [l for l in lines if not l.startswith("APIFY_TOKEN=")] + ["APIFY_TOKEN=" + token]
env.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"저장했어요(길이 {len(token)}).")
expiry = Path(__file__).resolve().parent / "history" / "token_expiry.txt"
if len(sys.argv) > 1:
    expiry.write_text(date.fromisoformat(sys.argv[1]).isoformat() + "\n")
    print("만료일을 기록했어요:", sys.argv[1])
else:
    print("만료일 알림을 위해 새 만료일을 history/token_expiry.txt 에 YYYY-MM-DD 로 적어 주세요.")
