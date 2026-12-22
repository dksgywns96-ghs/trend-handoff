#!/usr/bin/env python3
"""댓글 분석에 '주소만 넣기' 요청이 들어올 때까지 기다렸다가 끝나는 감시(2026-12-16 · 총괄 · 사용자 지시).

총괄 비서 2 가 백그라운드로 켜 둬요. 새 요청이 생기면 그 목록을 찍고 끝나고, 끝남 알림이 비서를 깨워요.
기다리는 동안 Claude 사용량 0 · 읽기만 · 네트워크 0. 이미 하나 돌고 있으면 두 번째는 바로 끝나요.
  python3 ops_check/comment_wait.py
"""
import fcntl
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
REQ = ROOT / "tiktok_tool" / "ext_requests"


def pending():
    out = []
    for p in REQ.glob("*.json"):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        state = r.get("state")
        if state == "pending" or (state == "reading" and time.time() - r.get("taken_at", 0) > 3 * 3600):
            out.append(r)
    return sorted(out, key=lambda r: r.get("at", 0))


def main():
    lock = open(ROOT / "ops_check" / ".comment_wait.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("이미 기다리는 감시가 하나 있어요. 이 알림은 무시하면 돼요.")
        return 0
    while True:
        rs = pending()
        if rs:
            print(f"새 댓글 요청 {len(rs)}개 — market_ext/댓글_읽는법.md 대로 읽고, 다 읽으면 이 감시를 다시 켜 주세요.")
            for r in rs:
                print(f"  {r.get('rid')}  {r.get('platform')}  {r.get('url')}")
            return 0
        time.sleep(15)


if __name__ == "__main__":
    sys.exit(main())
