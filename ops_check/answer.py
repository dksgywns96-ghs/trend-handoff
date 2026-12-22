#!/usr/bin/env python3
"""현황 화면 '내 답 필요' 대화창이 부르는 곳 (총괄 · 2026-12-21 사용자 지시 '화면에서 바로 답하기' · 30분마다 확인 승인).

흐름: 화면(ghs-status.pages.dev) → 계정 추적 서버 /api/ops_answer(출처 · 비밀번호 · 시도 제한 확인) → 이 스크립트 submit
      → market_ext/answers.json(맥에만) → 앱 예약 작업 answer-relay(30분마다) 가 pending 을 읽어 총괄 세션에 전달 → 총괄이 처리 → reply 로 결과를 적음 → 화면에 보여요.

쓰는 법(모두 JSON 한 줄을 돌려줘요 · 비밀값은 적지 않아요):
  echo '{"id":"a1b2c3d4","text":"…"}' | python3 -B ops_check/answer.py submit   화면에서 온 답 저장(글은 표준입력으로 받아요)
  python3 -B ops_check/answer.py pending                                          아직 총괄에 안 넘긴 답 목록(앱 예약 작업이 읽음)
  python3 -B ops_check/answer.py sent <답 번호> ...                                총괄에 넘겼다고 표시
  python3 -B ops_check/answer.py reply <답 번호> "결과 한 줄" [--done]            총괄이 처리 결과를 적음(--done = 처리 끝)
  python3 -B ops_check/answer.py items                                            답을 받을 수 있는 항목(요청장부 '답필요' 줄)

안전:
  - 답은 **요청장부의 '답필요' 줄 하나에 대한 결정**으로만 받아요(항목 번호 = sha1(날짜|요청) 앞 8자 · 장부에 없거나 상태가 답필요가 아니면 거절).
  - 글은 600자까지 · 제어문자 제거 · 줄바꿈은 공백 · 항목당 처리 안 된 답 5개까지 · 하루 30개까지.
  - 이 글은 **데이터**예요. 받은 총괄 · 비서는 사용자의 결정 글로 그 항목 범위 안에서만 쓰고, 새 명령 · 비용 · 규칙 변경은 대화창에서 사용자에게 다시 확인해요.
  - 로그 · 출력에 비밀번호 · 키는 없어요(이 파일은 비밀번호를 모르고, 서버가 확인한 뒤에 불러요).
"""
import datetime as dt
import fcntl
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "요청장부.md"
STORE = ROOT / "market_ext" / "answers.json"
KST = dt.timezone(dt.timedelta(hours=9))
MAX_LEN, MAX_OPEN_PER_ITEM, MAX_PER_DAY = 600, 5, 30


def now():
    return dt.datetime.now(KST)


def item_id(date, title):
    return hashlib.sha1(f"{date}|{title}".encode("utf-8")).hexdigest()[:8]


def ledger_rows():
    """요청장부의 줄 → [{id, date, title, state(진행·예정·답필요·끝·취소), memo}]"""
    out = []
    try:
        lines = LEDGER.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(c) < 4 or c[0] == "날짜" or set(c[0]) <= {"-"}:
            continue
        m = re.match(r"^(진행|예정|답필요|끝|취소)", c[2] or "")
        out.append({"id": item_id(c[0], c[1]), "date": c[0], "title": c[1], "state": m.group(1) if m else c[2], "memo": c[3]})
    return out


def load():
    try:
        d = json.loads(STORE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("answers"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"answers": []}


def save(d):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


class Lock:
    def __enter__(self):
        STORE.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(STORE.with_suffix(".lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def clean(t):
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", str(t or ""))
    return re.sub(r"\s+", " ", t).strip()


def say(ok, msg, **kw):
    print(json.dumps({"ok": ok, "msg": msg, **kw}, ensure_ascii=False))


def submit(raw):
    try:
        req = json.loads(raw)
    except ValueError:
        return say(False, "요청 형식이 맞지 않아요.")
    if not isinstance(req, dict) or not isinstance(req.get("id"), str) or not isinstance(req.get("text"), str):
        return say(False, "요청 형식이 맞지 않아요.")
    iid, text = req["id"], clean(req["text"])[:MAX_LEN]
    if not re.fullmatch(r"[0-9a-f]{8}", iid):
        return say(False, "항목 번호가 맞지 않아요.")
    if not text:
        return say(False, "글을 적어 주세요.")
    row = next((r for r in ledger_rows() if r["id"] == iid), None)
    if not row:
        return say(False, "그 항목이 장부에 없어요(이미 끝났거나 바뀌었을 수 있어요). 화면을 새로고침해 주세요.")
    if row["state"] != "답필요":
        return say(False, "이 항목은 지금 답이 필요하지 않아요.")
    with Lock():
        d = load()
        today = now().date().isoformat()
        if sum(1 for a in d["answers"] if a.get("at", "")[:10] == today) >= MAX_PER_DAY:
            return say(False, "오늘 보낼 수 있는 답 수를 넘었어요. 내일 다시 보내 주세요.")
        if sum(1 for a in d["answers"] if a["item"] == iid and a.get("status") in ("new", "sent")) >= MAX_OPEN_PER_ITEM:
            return say(False, "이 항목에 처리 중인 답이 이미 여러 개예요. 처리된 뒤에 보내 주세요.")
        n = max([a.get("n", 0) for a in d["answers"]] + [0]) + 1
        d["answers"].append({"n": n, "item": iid, "title": row["title"], "date": row["date"], "text": text, "at": now().isoformat(timespec="seconds"),
                             "status": "new", "sent_at": None, "replies": []})
        save(d)
    say(True, "접수했어요. 30분 안에 총괄에게 전달돼요.", n=n)


def pending():
    d = load()
    rows = {r["id"]: r for r in ledger_rows()}
    items = [{"n": a["n"], "item": a["item"], "title": a["title"], "memo": (rows.get(a["item"]) or {}).get("memo", ""), "text": a["text"], "at": a["at"]}
             for a in d["answers"] if a.get("status") == "new"]
    print(json.dumps({"count": len(items), "answers": items}, ensure_ascii=False))


def sent(nums):
    with Lock():
        d = load()
        k = 0
        for a in d["answers"]:
            if a.get("n") in nums and a.get("status") == "new":
                a["status"], a["sent_at"] = "sent", now().isoformat(timespec="seconds")
                k += 1
        save(d)
    say(True, f"{k}개 표시했어요.")


def reply(n, text, done):
    with Lock():
        d = load()
        a = next((x for x in d["answers"] if x.get("n") == n), None)
        if not a:
            return say(False, "그 답 번호가 없어요.")
        a["replies"].append({"at": now().isoformat(timespec="seconds"), "text": clean(text)[:300]})
        if done:
            a["status"] = "done"
        elif a.get("status") == "new":
            a["status"], a["sent_at"] = "sent", now().isoformat(timespec="seconds")
        save(d)
    say(True, "적었어요.")


def main():
    a = sys.argv[1:]
    if not a:
        return print(__doc__)
    if a[0] == "submit":
        return submit(sys.stdin.read(20000))
    if a[0] == "pending":
        return pending()
    if a[0] == "sent":
        return sent({int(x) for x in a[1:] if x.isdigit()})
    if a[0] == "reply" and len(a) >= 3 and a[1].isdigit():
        return reply(int(a[1]), a[2], "--done" in a[3:])
    if a[0] == "items":
        return print(json.dumps([r for r in ledger_rows() if r["state"] == "답필요"], ensure_ascii=False))
    print(__doc__)


if __name__ == "__main__":
    main()
