"""접수함 가져오기(12/20 · 사용자 승인 '접수함 만들기' · 비용 0 · 루트 접수함_자료형식.md)

학습 · 레퍼런스 칸이 맥에 못 보낸 주소를 브라우저가 잠가서 https://ghscontents.pages.dev/_inbox 에 넣어 두면,
계정 추적 서버가 2분마다 가져와 잠금을 풀고(node inbox_decrypt.mjs) 지금의 '주소 넣기'와 같은 길로 넣은 뒤 지워요.
- 토큰 = base64url(PBKDF2-SHA256(공통 비밀번호, "ghs-inbox-token-v1", 200000, 32)) · 패딩(=) 없음 · 저장 · 로그 X
- 로그에는 건수 · 결과만(주소 · 메모 · 토큰 X)
- 처리한 id 는 logs/inbox_done.json 에 적어 두 번 넣지 않음(지우기에 실패해도 다음 회차에 지우기만)
"""
import base64
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = "https://ghscontents.pages.dev/_inbox"
NODE = "/opt/homebrew/bin/node"
DONE = HERE / "logs" / "inbox_done.json"
KST = timezone(timedelta(hours=9))
UA = "ghs-account-tracker-inbox/1"


def token(pw):
    k = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), b"ghs-inbox-token-v1", 200000, 32)
    return base64.urlsafe_b64encode(k).rstrip(b"=").decode()


def _req(method, url, tok, timeout=20):
    """→ (상태 코드, JSON | None) · 연결 실패는 (0, None) · 오류 원문은 돌려주지 않음"""
    r = urllib.request.Request(url, method=method, headers={"Authorization": "Bearer " + tok, "User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            raw = f.read(400_000)
            code = f.status
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, OSError, ValueError):
        return 0, None
    try:
        return code, json.loads(raw or b"null")
    except ValueError:
        return code, None


def fetch(pw, tok):
    """→ [{id, ok, obj}] (오래된 것부터 · 50개까지) | None(아직 배포 전 404/503 · 연결 안 됨 · 토큰 틀림 등 → 조용히 다음 회차)"""
    code, d = _req("GET", URL, tok)
    if code != 200 or not isinstance(d, dict) or not isinstance(d.get("items"), list):
        return None if code != 200 else []
    items = [x for x in d["items"][:50] if isinstance(x, dict) and isinstance(x.get("id"), str) and 0 < len(x["id"]) <= 100]
    if not items:
        return []
    env = {"PATH": "/usr/bin:/bin", "INBOX_PW": pw}
    try:
        r = subprocess.run([NODE, str(HERE / "inbox_decrypt.mjs")], input=json.dumps({"items": items}), env=env,
                           capture_output=True, text=True, timeout=120)
        out = json.loads(r.stdout or "[]") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        out = None
    if not isinstance(out, list):
        return None  # 잠금 풀기 도구가 안 돌면 지우지 않고 다음 회차
    return [x for x in out if isinstance(x, dict) and isinstance(x.get("id"), str)]


def delete(tok, iid):
    from urllib.parse import quote
    code, _ = _req("DELETE", URL + "?id=" + quote(iid, safe=""), tok)
    return code == 200


def done_ids():
    try:
        if DONE.is_symlink():
            return {}
        d = json.loads(DONE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_done(iid, result):
    d = done_ids()
    d[iid] = {"at": datetime.now(KST).isoformat(timespec="seconds"), "result": str(result)[:20]}
    if len(d) > 500:
        d = dict(sorted(d.items(), key=lambda kv: str(kv[1].get("at") if isinstance(kv[1], dict) else ""))[-500:])
    DONE.parent.mkdir(exist_ok=True)
    tmp = DONE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, DONE)
