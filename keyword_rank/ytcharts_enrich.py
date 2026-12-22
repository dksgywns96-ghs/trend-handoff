#!/usr/bin/env python3
"""유튜브 차트(비서 2 · market_ext/ytcharts_날짜.json) 올리기 전 칸 더하기 (총괄 지시 12/8 · 비용 0)

- title_ko: 곡 제목을 짧은 한국어로(맥 claude -p · 도구 없음 · 캐시 history/ytcharts_ko.json · 고유 이름은 그대로 · 한국어 제목은 그대로).
- cross: 같은 곡이 우리 대시보드 YouTube 음원(trends.db youtube/sound 최근 7일) · TikTok 음원(tiktok/sound 최근 14일)에도 있으면
  ["youtube_sound", "tiktok_sound"] (제목 앞부분 · 괄호 · feat 뺀 글자로 맞춤).
원래 칸은 건드리지 않음 · 실패하면 칸 없이 올림.
"""
import json
import re
import sqlite3
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
CACHE = HERE / "history" / "ytcharts_ko.json"
CLAUDE = "/opt/homebrew/bin/claude"

PROMPT = """유튜브 음악 차트의 곡 제목을 한국 기획자가 읽기 쉽게 짧은 한국어로 옮겨 줘.
- 사람 · 그룹 · 곡의 고유 이름은 원래 글자 그대로 두고, 뜻이 있는 말만 옮겨. 이미 한국어면 그대로.
- 괄호 속 feat · Remix · Official 같은 말은 빼도 돼. 30자 안.
- 모르면 원래 제목 그대로. 지어내지 마.
답은 JSON 배열만: [{{"i":0,"ko":"…"}}]

{items}
"""


def norm(t):
    t = re.split(r"\s*[\(\[（【]|\s+feat\.?|\s+ft\.?|\s+[—–-]\s+", str(t or ""), flags=re.I)[0]
    return re.sub(r"[^\w]+", "", t.lower())


def _rows(obj):
    for c in obj.get("charts") or []:
        for r in c.get("rows") or []:
            if isinstance(r, dict) and r.get("title"):
                yield r


def _ask(titles):
    items = "\n".join(json.dumps({"i": i, "t": t}, ensure_ascii=False) for i, t in enumerate(titles))
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([CLAUDE, "-p", "--model", "sonnet", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                            "--output-format", "json"], input=PROMPT.format(items=items), capture_output=True, text=True,
                           timeout=900, cwd=tmp)
    text = json.loads(r.stdout).get("result", "") if r.returncode == 0 else ""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\[", text):
        try:
            arr, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(arr, list):
            return {titles[int(x["i"])]: str(x.get("ko") or "").strip()[:40] for x in arr
                    if isinstance(x, dict) and str(x.get("i", "")).isdigit() and int(x["i"]) < len(titles) and x.get("ko")}
    return {}


def ours():
    """우리 음원 목록 → {정규화 제목: 목록 이름들}"""
    out = {}
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return out
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    for plat, days in (("youtube", 7), ("tiktok", 14)):
        for (t,) in c.execute("select distinct title from items where platform=? and kind='sound' and date>=?",
                              (plat, (date.today() - timedelta(days=days)).isoformat())):
            n = norm(t)
            if len(n) >= 3:
                out.setdefault(n, set()).add(f"{plat}_sound")
    c.close()
    return out


def enrich(obj, log=print):
    rows = list(_rows(obj))
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    todo = list(dict.fromkeys(r["title"] for r in rows if r["title"] not in cache))
    if re.search(r"[가-힯]", ""):  # (자리 지킴)
        pass
    for i in range(0, len(todo), 60):
        try:
            cache.update(_ask(todo[i:i + 60]))
        except Exception as e:  # noqa: BLE001
            log(f"  ytcharts 번역 묶음 건너뜀: {type(e).__name__}")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    O = ours()
    nc = 0
    for r in rows:
        if cache.get(r["title"]):
            r.setdefault("title_ko", cache[r["title"]])
        x = sorted(O.get(norm(r["title"]), set()))
        if x:
            r["cross"] = x
            nc += 1
    log(f"  ytcharts 한국어 제목 {sum(1 for r in rows if r.get('title_ko'))}/{len(rows)} · 우리 음원 목록과 같은 곡 {nc}줄")
    return obj


if __name__ == "__main__":
    import sys
    d = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    enrich(d)
    rs = list(_rows(d))
    for r in rs[:8]:
        print(r["title"][:40], "→", r.get("title_ko"), r.get("cross"))
