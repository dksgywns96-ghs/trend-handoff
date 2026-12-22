#!/usr/bin/env python3
"""GitHub 비상 배포 문지기(2026-12-22 · 총괄 일감) — 맥이 주(수집 + 평소 배포), GitHub 는 맥이 못 한 날만 하루 한 번.

daily.yml 의 첫 단계에서 불러요. 결과는 $GITHUB_OUTPUT 의 skip=true|false 와 reason 한 줄.
  1) 지금 사이트의 공개 표식(deploy_stamp.json · build.py 가 매 빌드에 둠)이 '오늘(KST)'이면 → skip (맥이 이미 배포함)
  2) 표식이 없으면(처음 켠 날 · 옛 사이트) 저장소의 data/deploy_check.json 의 at(맥이 배포 직후 올림)이 오늘이면 → skip
  3) 지금 사이트가 쓴 수집 자료(runs_at)가 이 저장소의 trends.db 보다 새로우면 → 배포하지 않고 실패 처리(옛 자료로 되돌림 방지 · 알림)
  4) 사이트 주소를 못 받으면(인터넷 흔들림) → 저장소 표식으로만 판단
비밀값은 쓰지도 · 찍지도 않아요(공개 주소와 저장소 파일만).
"""
import json, os, sqlite3, sys, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
STAMP_URL = "https://ghscontents.pages.dev/deploy_stamp.json"


def out(skip, reason):
    print(f"비상 배포 확인: skip={skip} · {reason}")
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write("skip=" + ("true" if skip else "false") + "\n")


def parse(t):
    try:
        d = datetime.fromisoformat(t)
        return d if d.tzinfo else d.replace(tzinfo=KST)
    except Exception:
        return None


def live_stamp():
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(STAMP_URL, headers={"User-Agent": "trend-dashboard-emergency"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode()), "ok"
        except ValueError:
            return None, "missing"       # 200 으로 다른 쪽(HTML)이 오는 사이트 = 표식 없음
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, "missing"   # 아직 표식이 없는 사이트(처음 켠 날)
            last = f"HTTP {e.code}"
        except Exception as e:
            last = type(e).__name__
    return None, f"error:{last}"


def repo_runs_at():
    try:
        c = sqlite3.connect(f"file:{ROOT / 'data' / 'trends.db'}?mode=ro", uri=True)
        try:
            return c.execute("SELECT max(finished_at) FROM runs").fetchone()[0]
        finally:
            c.close()
    except Exception:
        return None


def password_ok():
    """--password: 저장소 비밀값(SITE_PASSWORD · ACCESS_PATH)이 지금 사이트의 gate.json 을 푸는지(mac_run.py opens() 와 같은 방식).
    사이트에 gate.json 이 아직 없으면(처음 만드는 사이트) 통과. 값은 출력하지 않아요."""
    import base64
    try:
        req = urllib.request.Request("https://ghscontents.pages.dev/gate.json", headers={"User-Agent": "trend-dashboard-emergency"})
        with urllib.request.urlopen(req, timeout=20) as r:
            g = json.loads(r.read().decode())
        b = base64.b64decode(g["data"])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print("지금 사이트에 gate.json 이 없어요 - 비밀번호 확인 건너뜀")
            return 0
        print(f"::error::지금 사이트의 잠금 자료를 못 받음(HTTP {e.code}) - 배포하지 않아요")
        return 1
    except Exception as e:
        print(f"::error::지금 사이트의 잠금 자료를 못 받음({type(e).__name__}) - 배포하지 않아요")
        return 1
    pw, ap = os.environ.get("SITE_PASSWORD", "").strip(), os.environ.get("ACCESS_PATH", "")
    if not pw or not ap:
        print("::error::저장소 비밀값(SITE_PASSWORD · ACCESS_PATH)이 비어 있어요 - 배포하지 않아요")
        return 1
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    try:
        k = PBKDF2HMAC(hashes.SHA256(), 32, base64.b64decode(g["salt"]), int(g["iter"])).derive(pw.encode())
        ok = AESGCM(k).decrypt(b[:12], b[12:], None).decode() == ap
    except Exception:
        ok = False
    print("비밀번호 확인: 지금 사이트와 같아요" if ok else "::error::저장소 비밀값이 지금 사이트와 달라요 - 사이트를 덮어쓰지 않으려고 배포하지 않아요")
    return 0 if ok else 1


def main():
    if "--password" in sys.argv:
        return password_ok()
    today = datetime.now(KST).date()
    stamp, st = live_stamp()
    if stamp:
        at = parse(stamp.get("at") or "")
        if at and at.astimezone(KST).date() == today:
            out(True, f"오늘 이미 배포됨({stamp.get('by', '?')} · {at.astimezone(KST):%H:%M}) - 비상 배포 안 함")
            return 0
        live_runs, mine = parse(stamp.get("runs_at") or ""), parse(repo_runs_at() or "")
        if live_runs and (not mine or live_runs > mine + timedelta(seconds=5)):
            print("::error::지금 사이트가 저장소보다 새 수집 자료로 만들어졌어요(맥이 자료를 못 올렸을 수 있음) - 옛 자료로 되돌리지 않으려고 배포하지 않아요")
            out(True, "저장소 자료가 사이트보다 옛것 - 배포 거부")
            return 1
    else:
        try:
            chk = json.loads((ROOT / "data" / "deploy_check.json").read_text(encoding="utf-8"))
            at = parse(chk.get("at") or "")
            if at and at.astimezone(KST).date() == today:
                out(True, f"사이트 표식 {st} · 저장소 기록상 오늘 배포됨({at.astimezone(KST):%H:%M}) - 비상 배포 안 함")
                return 0
        except Exception:
            pass
    out(False, f"오늘 아직 배포 안 됨(사이트 표식 {st}) - 비상 배포 진행")
    return 0


if __name__ == "__main__":
    sys.exit(main())
