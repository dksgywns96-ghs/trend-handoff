"""IP 요약(사용자 12/14): 브리프 IP 카드 제목 키 → {basic, why, how_consumed, recent[], lpi, plat_note, basis} → data/market/ip_summary.json
맥 claude -p(비용 0) · 이미 만든 IP 는 근거 서명이 같으면 건너뜀. python3 ip_summary.py [--force] [--dry]"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import china_explain as ce  # noqa: E402
import weekly_brief as W  # noqa: E402

CLAUDE, MODEL = "/opt/homebrew/bin/claude", "sonnet"
OUT = W.REPO / "data" / "market" / "ip_summary.json"
LPI_NOTE = "Let's Play Index 숫자예요 · 게임 · YouTube 한정 · 그 사이트가 자기 DB 로 센 표본이라 실제 전체와는 달라요."
PROMPT = """당신은 기획팀(로블록스 · 애니 쇼츠 채널)을 돕는 트렌드 조사원입니다. 아래 IP 마다 짧은 요약을 JSON 배열로만 답하세요(설명 · 코드블록 없이).
규칙: 쉬운 한국어 · 한 칸 1~2문장(최대 90자) · 모르거나 근거가 없는 것은 지어내지 말고 '확인 못 했어요' · 추측은 '~으로 보여요' · 아래 근거에 없는 숫자는 쓰지 않기.
칸: i(번호) · basic(기본 내용: 무엇인지) · why(요즘 유행 이유: 근거의 영상 제목 · 숫자에서 읽히는 것) · how_consumed(어떻게 소비되나: 플레이 영상 · 클립 · 밈 · 음악 · 굿즈 등).
[{{"i":0,"basic":"...","why":"...","how_consumed":"..."}}]

{items}"""


def lpi_games():
    """LPI 게임 숫자: letsplayindex_games_*.json(상세 · 있으면) 위에 letsplayindex_*.json(30개 요약)을 이름으로 합침."""
    out = {}
    root = W.ROOT / "market_ext"
    for pat in ("letsplayindex_2*.json", "letsplayindex_games_2*.json"):
        fs = sorted(root.glob(pat))
        if not fs:
            continue
        try:
            d = json.loads(fs[-1].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for g in d.get("games") or []:
            if isinstance(g, dict) and g.get("name"):
                key = g.get("ip") or g["name"]
                new = {k: v for k, v in g.items() if v not in (None, "")} | {"_date": d.get("date")}
                old = out.get(key)
                if old and "views_7d" in old and old.get("name") != g["name"] and "views_7d_diff_pct" in new:  # 같은 IP 의 다른 게임(GTA V · VI) → 7 · 30일 합 · 증감은 큰 쪽
                    for f in ("views_7d", "videos_7d", "views_30d", "videos_30d"):
                        if num(old.get(f)) is not None and num(new.get(f)) is not None:
                            old[f] = str(num(old[f]) + num(new[f]))
                    old["name"] = f"{old['name']} + {g['name']}"
                    continue
                out.setdefault(key, {}).update(new)
    return out


def num(x):
    try:
        return int(str(x).replace(",", ""))
    except ValueError:
        return None


def cards():
    """최신 브리프 IP 카드 → {IP이름: {plats, recent[], cat}}"""
    fs = sorted(W.MARKET.glob("brief_2*.json"))
    b = json.loads(fs[-1].read_text(encoding="utf-8"))
    res = {}
    for s in b.get("sections") or []:
        if s.get("key") != "ip":
            continue
        for p in s.get("platforms") or []:
            for it in p.get("items") or []:
                e = res.setdefault(it["title"], {"plats": [], "recent": [], "n": {}})
                e["plats"].append(p["platform"])
                e["n"][p["platform"]] = it.get("metric")
                for r in ([{"title": it.get("title_orig"), "url": it.get("url"), "thumb": it.get("thumb"), "views": None}] + (it.get("rep") or []))[:4]:
                    if isinstance(r, dict) and r.get("url") and r["url"] not in [x["url"] for x in e["recent"]]:
                        e["recent"].append({"title": str(r.get("title") or "")[:90], "channel": r.get("channel") or r.get("ch") or "", "views": r.get("views") or r.get("n"),
                                            "url": r["url"], "thumb": r.get("thumb"), "plat": p["platform"]})
    return res


def ask(batch):
    blocks = []
    for i, (name, ev) in enumerate(batch):
        blocks.append(f"### i={i} · IP: {name} · 분류: {ev['cat'] or '없음'}\n" + "\n".join(f"- {x}" for x in ev["lines"]))
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--tools", "", "--strict-mcp-config", "--no-session-persistence", "--output-format", "json"],
                           input=PROMPT.format(items="\n\n".join(blocks)), capture_output=True, text=True, timeout=900, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    dec = json.JSONDecoder()
    for m in re.finditer(r"\[", res.get("result", "")):
        try:
            arr, _ = dec.raw_decode(res["result"], m.start())
        except ValueError:
            continue
        if isinstance(arr, list) and any(isinstance(x, dict) for x in arr):
            return {int(x["i"]): x for x in arr if isinstance(x, dict) and str(x.get("i", "")).isdigit() and int(x["i"]) < len(batch)}
    raise ValueError("JSON 없음")


def run(force=False, dry=False, push=True):
    find, cat = W.ip_finder()
    cs, lpi = cards(), lpi_games()
    names_map = {}
    try:
        import ip_coverage
        names_map = getattr(ip_coverage, "LPI_MAP", {}) or {}
    except Exception:  # noqa: BLE001
        pass
    doc = {}
    try:
        doc = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    items = doc.setdefault("items", {})
    todo = []
    for name, c in cs.items():
        g = next((v for k, v in lpi.items() if find(k) and name in find(k)), None) or lpi.get(name)
        lines = [f"우리가 모은 인기 영상 줄 수: " + ", ".join(f"{p} {n}건" for p, n in c["n"].items() if n)]
        lines += [f"대표 영상({r['plat']}): {r['title']}" + (f" · 조회 {r['views']}" if r.get("views") else "") for r in c["recent"][:4]]
        lp = None
        if g:
            lp = {"views_7d": num(g.get("views_7d")), "videos_7d": num(g.get("videos_7d")), "rank": num(g.get("rank")), "url": g.get("url"), "date": g.get("_date"), "note": LPI_NOTE}
            for k in ("views_30d", "videos_30d", "channels_7d", "views_7d_diff_pct", "views_30d_diff_pct", "videos_7d_diff_pct", "most_viewed", "name"):
                if g.get(k) not in (None, ""):
                    lp[k] = g[k]
            if isinstance(g.get("top_channels"), list):
                lp["top_channels"] = [{"name": c.get("name"), "views_total": c.get("views")} for c in g["top_channels"][:5] if isinstance(c, dict)]  # 누적 조회(7일 아님)
            if isinstance(lp.get("most_viewed"), dict):
                lp["most_viewed"] = {k: lp["most_viewed"].get(k) for k in ("title", "channel", "views", "url") if lp["most_viewed"].get(k) is not None}
            lines.append(f"Let's Play Index(게임 · YouTube 한정 · 자기 DB): 7일 조회 {lp['views_7d']} · 영상 {lp['videos_7d']}개" + (f" · 7일 조회 이전 기간 대비 {lp['views_7d_diff_pct']}%" if lp.get("views_7d_diff_pct") is not None else "")
                         + (f" · 30일 조회 {lp['views_30d']} (이전 대비 {lp.get('views_30d_diff_pct')}%)" if lp.get("views_30d") else "")
                         + (f" · 상위 채널 {', '.join(str(c['name']) for c in lp.get('top_channels', [])[:3])}" if lp.get("top_channels") else "")
                         + (f" · 가장 많이 본 영상 '{lp['most_viewed'].get('title')}'" if isinstance(lp.get("most_viewed"), dict) and lp["most_viewed"].get("title") else ""))
        sig = hashlib.sha1(json.dumps([lines, c["plats"]], ensure_ascii=False).encode()).hexdigest()[:12]
        e = items.get(name)
        if e and e.get("sig") == sig and not force:
            continue
        todo.append((name, {"cat": cat.get(name), "lines": lines, "lp": lp, "recent": c["recent"][:5], "plats": sorted(set(c["plats"])), "sig": sig}))
    print(f"IP {len(cs)}개 · 새로 만들 것 {len(todo)}개")
    for i in range(0, len(todo), 8):
        batch = todo[i:i + 8]
        try:
            got = ask(batch)
        except Exception as e:  # noqa: BLE001
            print("  건너뜀:", type(e).__name__, str(e)[:80])
            continue
        for j, (name, ev) in enumerate(batch):
            x = got.get(j)
            if not x or not x.get("basic"):
                continue
            plat_note = ""
            if ev["lp"] and ev["lp"].get("views_7d") is not None and set(ev["plats"]) & {"tiktok", "instagram"}:
                plat_note = f"TikTok · Instagram 에서 뜨는 게임이에요. 다른 곳 근거로 YouTube 쪽 7일 조회 {ev['lp']['views_7d']:,} · 영상 {ev['lp']['videos_7d']:,}개(Let's Play Index)."
            items[name] = {"basic": str(x["basic"])[:200], "why": str(x.get("why") or "")[:200], "how_consumed": str(x.get("how_consumed") or "")[:200],
                           "recent": ev["recent"], **({"lpi": ev["lp"]} if ev["lp"] else {}), **({"plat_note": plat_note} if plat_note else {}),
                           "cat": ev["cat"], "basis": f"우리 영상 {len(ev['recent'])}개" + (" + LPI 숫자" if ev["lp"] else ""), "sig": ev["sig"]}
        print(f"  {min(i + 8, len(todo))}/{len(todo)}")
    for k in [k for k in items if k not in cs and len(items) > 80]:  # 오래된 것은 80개 넘을 때만 정리
        items.pop(k)
    doc.update({"updated": datetime.now().isoformat(timespec="minutes"), "kind": "ip_summary", "lpi_note": LPI_NOTE})
    if dry:
        return doc
    ce.lock_wait()
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT)
    if push:
        for a in (["add", "data/market/ip_summary.json"], ["commit", "-m", f"market: IP 요약 {len(items)}개\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"],
                  ["pull", "--rebase", "--autostash"], ["push"]):
            ce.git(ce.REPO, *a)
    return doc


if __name__ == "__main__":
    run(force="--force" in sys.argv, dry="--dry" in sys.argv)
