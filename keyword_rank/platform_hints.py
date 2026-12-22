#!/usr/bin/env python3
"""탭마다 '이번 주 기획 힌트' 3줄 (총괄 지시 C · 2026-12-08 · 비용 0)

- 입력: 대시보드 저장소의 **공개 자료만** — `data/market/*.json`(Vosscore · Buzzlytics · 이번 달 누적 · Spytrend ·
        HypeAuditor · 빌리빌리 · 도우인) + `data/trends.db`(YouTube · TikTok 공개 순위). 팀 자료(계정 추적 · 팀 곡)는 읽지 않고,
        `own:true`(우리 팀) 줄도 뺀다.
- 판단: 이 맥의 `claude -p`(추가 요금 없음). 각 플랫폼마다 "우리 분야(Roblox · 애니 쇼츠)에 이번 주 쓸 만한 것" 3줄 · 줄마다 근거 링크 1개.
  링크는 후보 목록에 있는 주소만 쓴다(지어낸 주소 금지 → 후보 번호로 받고 주소는 여기서 붙임).
- 출력: `data/market/hints_YYYY-MM-DD.json` = {"youtube":[{"text","url"}], "tiktok":[...], "instagram":[...], "china":[...]}
- 매주 월 10:30(launchd `com.ghs.platform-hints` · ops_check/catchup.py 로 감쌈) · 설명 작업과 같은 잠금 · 실패하면 지난 파일 그대로.

시험: python3 -B platform_hints.py --facts-only   (후보만 보여 줌 · 아무것도 안 씀)
"""
import argparse
import fcntl
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
CLAUDE = "/opt/homebrew/bin/claude"
MODEL = "sonnet"
PLATFORMS = ["youtube", "tiktok", "instagram", "china"]
PER = 40  # 플랫폼마다 후보 수 상한
FIELD = re.compile(r"roblox|robux|anime|animation|animated|cartoon|minecraft|brookhaven|blox|애니|만화|로블록스|"
                   r"마인크래프트|アニメ|ロブロックス|マイクラ|罗布乐思|动画|动漫|二次元|我的世界|游戏", re.I)


def latest(prefix):
    fs = sorted(MARKET.glob(f"{prefix}_*.json"))
    if not fs:
        return None
    try:
        return json.loads(fs[-1].read_text())
    except (OSError, ValueError):
        return None


def cand(out, title, url, src, **kw):
    if not title or not url or kw.pop("own", False):
        return
    t = str(title).strip().replace("\n", " ")[:140]
    out.append({"t": t, "url": url, "src": src, **{k: v for k, v in kw.items() if v not in (None, "", [], False)},
                "field": bool(kw.get("field")) or bool(FIELD.search(t + " " + str(kw.get("acct", ""))))})


def from_market(out, platform, n=15):
    m = latest(f"month_{platform}")
    if m:
        vids = sorted(m.get("videos", {}).values(), key=lambda v: -(v.get("views") or 0))
        for v in vids[:n]:
            cand(out, v.get("title"), v.get("url"), f"이번 달 누적({','.join(v.get('sources') or [])})",
                 views=v.get("views"), acct=v.get("account"), own=v.get("own"), field=v.get("field"))
    for src in (f"vosscore_{platform}_weekly", f"buzzlytics_{platform}_weekly"):
        d = latest(src)
        for it in (d or {}).get("items", [])[:n]:
            cand(out, it.get("title"), it.get("url"), src.split("_")[0] + " 주간", rank=it.get("rank"),
                 views=it.get("views"), acct=it.get("account"), own=it.get("own"), field=it.get("field"))


def from_db(out, platform, kinds, regions=("KR", "US", "JP"), n=8):
    db = REPO / "data" / "trends.db"
    if not db.exists():
        return
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        for kind in kinds:
            row = con.execute("select max(date) from items where platform=? and kind=?", (platform, kind)).fetchone()
            if not row or not row[0]:
                continue
            for region in regions:
                for rank, title, url in con.execute(
                        "select rank,title,url from items where platform=? and kind=? and region=? and date=? "
                        "order by rank limit ?", (platform, kind, region, row[0], n)):
                    cand(out, title, url, f"대시보드 {kind} {region} {row[0]}", rank=rank)
    finally:
        con.close()


def gather():
    c = {p: [] for p in PLATFORMS}
    from_market(c["youtube"], "youtube")
    from_db(c["youtube"], "youtube", ["shorts", "keyword"])
    from_market(c["tiktok"], "tiktok")
    from_db(c["tiktok"], "tiktok", ["keyword", "video"])
    from_market(c["instagram"], "instagram")
    sp = latest("spytrend") or {}
    reels = sp.get("reels") or {}
    for r in ((reels.get("items") if isinstance(reels, dict) else reels) or [])[:12]:
        if isinstance(r, dict):
            cand(c["instagram"], r.get("caption") or r.get("title"), r.get("url"), "Spytrend 릴스",
                 views=r.get("views") or r.get("plays"), acct=r.get("username") or r.get("account"))
    ha = latest("hypeauditor") or {}
    for lst in ha.get("lists", []):
        if lst.get("category") in ("gaming", "humor") or lst.get("country") == "KR":
            for it in lst.get("items", [])[:4]:
                cand(c["instagram"], f"@{it.get('username')} ({lst.get('country')} {lst.get('category')} {it.get('rank')}위 · "
                     f"{'/'.join(it.get('categories') or [])})", it.get("url"), "HypeAuditor 계정 순위",
                     followers=it.get("followers"), own=it.get("our_team"), field=it.get("field"))
    bl = latest("bilibili") or {}
    for key, pg in (bl.get("pages") or {}).items():
        items = pg.get("items", pg) if isinstance(pg, dict) else pg
        for it in (items if isinstance(items, list) else [])[:10]:
            if isinstance(it, dict):
                cand(c["china"], it.get("title_ko") or it.get("title"), it.get("url"), f"빌리빌리 {key}",
                     genre=it.get("genre"), views=it.get("views"), field=it.get("genre") in ("게임", "애니·만화"))
    dy = latest("douyin") or {}
    for lst in dy.get("lists", []):
        if isinstance(lst, dict):
            for it in lst.get("items", [])[:8]:
                if isinstance(it, dict):
                    cand(c["china"], it.get("title_ko") or it.get("title"), it.get("url"),
                         f"도우인 {lst.get('name') or lst.get('key') or ''}".strip(), genre=it.get("genre"),
                         plays=it.get("plays"), field=it.get("genre") in ("게임", "애니·만화"))
    for p in PLATFORMS:  # 같은 주소는 한 번 · 우리 분야 먼저 · 상한
        seen, keep = set(), []
        for x in sorted(c[p], key=lambda x: not x["field"]):
            if x["url"] not in seen:
                seen.add(x["url"])
                keep.append(x)
        c[p] = keep[:PER]
    return c


PROMPT = """너는 Roblox 애니메이션 쇼츠(스토리형 · 짧은 세로 영상)를 만드는 한국 팀의 기획 도우미야.
아래는 {date} 기준 플랫폼별 **공개 순위 후보**야(번호 · 제목 · 출처 · 숫자 · field=우리 분야 신호).
플랫폼마다 "우리 분야(Roblox · 애니 쇼츠)에 이번 주 쓸 만한 것" 3줄을 써 줘.
- 한 줄 = 쉬운 한국어 한 문장(60자 안). 무엇이 떠 있고, 우리 쇼츠에 어떻게 쓸 수 있는지(소재 · 형식 · 캐릭터 · 밈).
- 줄마다 근거 후보 번호 하나(id). 후보에 없는 사실은 지어내지 마. 우리 분야와 먼 것뿐이면 그나마 쓸 만한 형식 · 밈으로.
- 3줄은 서로 다른 후보 · 다른 아이디어로.
- 답은 JSON 객체만: {{"youtube":[{{"text":"...","id":"y3"}}, ...], "tiktok":[...], "instagram":[...], "china":[...]}}

후보:
{items}
"""


def ask(prompt):
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=prompt, capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text, dec = res.get("result", ""), json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and any(k in obj for k in PLATFORMS):
            return obj
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


def git(*a):
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=180)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--facts-only", action="store_true")
    args = ap.parse_args()
    today = date.today().isoformat()
    lock = open(HERE / "history" / ".explain_job.lock", "w")
    if not args.facts_only:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # 설명 작업과 겹치지 않게(겹치면 catchup 이 15분 뒤 다시)
        except OSError:
            print("설명 작업이 도는 중 · 나중에 다시")
            return 1
        git("pull", "-q", "--rebase", "origin", "main")
    c = gather()
    ids, lines = {}, []
    for p in PLATFORMS:
        lines.append(f"[{p}]")
        for i, x in enumerate(c[p]):
            k = f"{p[0]}{i}"
            ids[k] = (p, x["url"])
            info = {kk: vv for kk, vv in x.items() if kk not in ("url",)}
            lines.append(f"{k} " + json.dumps(info, ensure_ascii=False))
    if args.facts_only:
        print("\n".join(lines))
        return 0
    try:
        raw = ask(PROMPT.format(date=today, items="\n".join(lines)))
    except Exception as e:  # noqa: BLE001
        print(f"힌트 실패 · 지난 파일 그대로: {type(e).__name__} {str(e)[:120]}")
        return 1
    out = {}
    for p in PLATFORMS:
        rows = []
        for h in raw.get(p) or []:
            if not isinstance(h, dict):
                continue
            k, text = str(h.get("id", "")), str(h.get("text", "")).strip()[:120]
            if text and k in ids and ids[k][0] == p and ids[k][1] not in [r["url"] for r in rows]:
                rows.append({"text": text, "url": ids[k][1]})
        out[p] = rows[:3]
    if sum(len(v) for v in out.values()) < 4:
        print(f"힌트가 너무 적어요({sum(len(v) for v in out.values())}) · 지난 파일 그대로")
        return 1
    dst = MARKET / f"hints_{today}.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    git("add", str(dst.relative_to(REPO)))
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("바뀐 것 없음")
        return 0
    git("commit", "-q", "-m", f"hints: {today} 탭별 이번 주 기획 힌트(공개 자료만 · 맥 claude -p)")
    for _ in range(3):
        if git("push", "-q").returncode == 0:
            print(f"힌트 올림 · {dst.name} · " + " · ".join(f"{p} {len(out[p])}" for p in PLATFORMS))
            return 0
        git("pull", "-q", "--rebase", "origin", "main")
    print("push 실패 · 다음에 다시")
    return 1


if __name__ == "__main__":
    sys.exit(main())
