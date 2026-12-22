#!/usr/bin/env python3
"""비슷한 채널 후보 — 키워드 쪽 출처 두 개(총괄 지시 2026-12-08 · 형식은 루트 `자료형식_후보채널.md`).

1) keyword_trends : 지난 30일 순위 자료(대시보드 trends.db · vosscore · buzzlytics · Spytrend 릴스 · 이번 달 누적)에서
   우리 분야(Roblox · 애니 · 게임 IP) 영상을 2번 이상 올린 계정. 플랫폼마다 위 40곳 · 계정마다 근거 3개까지.
2) keyword_ip     : 지금 뜨는 유행 IP(ip_explain · 이번 주 브리프 IP 카드)를 다룬 영상을 올린 계정 + 이유
   (IP 사전 이름 · 이미 만든 IP 분석 '왜 지금' · 영상 한국어 설명 genre 를 다시 씀 · claude 새 호출 0).
   IP 마다 5곳 · 계정마다 근거 3개까지.
- 결과: 루트 market_ext/candidates/<출처>_YYYY-MM-DD.json (git 밖 · 올리지 않음 · 같은 날 덮어씀).
- YouTube 채널 id 는 계정 추적 DB vid_channel(영상 → 채널)에서만 찾음 · 못 찾으면 id 빈칸 + evidence.video_url
  (계정 추적이 합칠 때 영상 주소로 풀 수 있게). API · Apify · claude 호출 0 · 비용 0.
- 우리 팀(own · ghs 계정 · 계정 추적 own)은 뺌.
설명 작업(trend-explain 11:00 · 18:30) 끝에 돈다(새 예약 시각 없음).
"""
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import china_explain as cx
import video_explain as ve

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
OUT = ROOT / "market_ext" / "candidates"
KST = timezone(timedelta(hours=9))
DAYS = 30
PER_PLATFORM = 40
PER_IP = 5
EVID = 3
FIELD = re.compile(r"roblox|robux|anime|animation|animated|cartoon|minecraft|brookhaven|bloxfruit|blox ?fruits|"
                   r"애니|만화|로블록스|마인크래프트|アニメ|ロブロックス|マイクラ|マインクラフト", re.I)
KIDS = re.compile(r"\bkids?\b|for children|nursery|cocomelon|toddler|어린이|동요|童謡|キッズ", re.I)
TEAM = re.compile(r"^@?ghs", re.I)
FIELD_GENRES = {"게임", "애니·만화"}


def log(msg):
    with (HERE / "history" / "candidates.log").open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def _j(p, d=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return d


def norm(s):
    return re.sub(r"[^0-9a-z぀-ヿ㐀-鿿가-힣]", "", str(s or "").lower())


def tokens(s):
    return set(re.findall(r"[0-9a-z぀-ヿ㐀-鿿가-힣]+", str(s or "").lower()))


def yt_vid(url):
    m = re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", str(url or ""))
    return m[1] if m else None


class Tracker:
    """계정 추적 DB(읽기만): YouTube 영상 → 채널 id · 우리 팀 이름."""
    def __init__(self):
        self.vid, self.team = {}, set()
        if not TRACKER.exists():
            return
        c = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True)
        try:
            for vid, cid, ct in c.execute("select video_id, channel_id, channel_title from vid_channel"):
                self.vid[vid] = (cid, ct)
            for vid, cid in c.execute("select video_id, channel_id from videos"):
                self.vid.setdefault(vid, (cid, None))
            for q in ("select channel_id from channels where own=1", "select title from channels where own=1",
                      "select handle from tt_accounts where own=1", "select handle from ig_accounts where own=1"):
                self.team |= {norm(r[0]) for r in c.execute(q) if r[0]}
        except sqlite3.Error as e:
            log(f"계정 추적 DB 읽기 일부 실패: {type(e).__name__}")
        c.close()


def rows(tr):
    """지난 30일 순위 자료의 영상 줄 → [{platform, account, title, url, views, field, where}] (같은 영상은 한 줄)."""
    since = (datetime.now() - timedelta(days=DAYS)).strftime("%Y-%m-%d")
    out = {}

    def add(plat, account, title, url, views=None, field=None, where="", own=False):
        if not url or not account or str(own).lower() == "true":
            return
        acc = str(account).strip()
        if TEAM.match(acc) or norm(acc) in tr.team:
            return
        k = ve.key_of(url)
        r = out.setdefault(k, {"platform": plat, "account": acc, "title": str(title or ""), "url": url,
                               "views": 0, "field": False, "where": set()})
        try:
            r["views"] = max(r["views"], int(views or 0))
        except (TypeError, ValueError):
            pass
        r["field"] = r["field"] or bool(field is True or str(field).lower() == "true" or FIELD.search(f"{title} {acc}"))
        if where:
            r["where"].add(where)
    db = REPO / "data" / "trends.db"
    if db.exists():
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for plat, kind, title, url, extra in c.execute(
                "select platform, kind, title, url, extra from items where date>=? and kind!='keyword' and not (platform='tiktok' and kind='sound')",
                (since,)):
            try:
                ex = json.loads(extra or "{}")
            except ValueError:
                ex = {}
            add(plat, ex.get("channel") or ex.get("author"), title, url, ex.get("views"), where=f"대시보드 {plat} {kind}")
        c.close()
    for src in ("vosscore", "buzzlytics"):
        for f in MARKET.glob(f"{src}_*_*_*.json"):
            m = re.match(rf"{src}_(\w+?)_(\w+?)_(\d{{4}}-\d\d-\d\d)\.json$", f.name)
            if not m or m[3] < since:
                continue
            for it in (_j(f, {}) or {}).get("items") or []:
                add(m[1], it.get("account"), it.get("title"), it.get("url"), it.get("views"), it.get("field"),
                    f"{src} {m[1]} {m[2]}", it.get("own"))
    for f in MARKET.glob("spytrend_2*.json"):
        if f.stem.split("_")[-1] < since:
            continue
        sp = _j(f, {}) or {}
        for k in ("reels", "reels_kr"):
            for it in (sp.get(k) or {}).get("items") or []:
                add("instagram", it.get("account"), it.get("title"), it.get("url"), it.get("views"), where=f"Spytrend {k}")
    for plat in ("youtube", "tiktok", "instagram"):
        for f in MARKET.glob(f"month_{plat}_*.json"):
            for it in ((_j(f, {}) or {}).get("videos") or {}).values():
                if str(it.get("last_seen", ""))[:10] >= since:
                    add(plat, it.get("account"), it.get("title"), it.get("url"), it.get("views"), it.get("field"),
                        f"이번 달 {plat}", it.get("own"))
    # 영상 한국어 설명의 genre(게임 · 애니·만화)도 우리 분야로 봄
    vx = (_j(MARKET / "video_explain.json", {}) or {}).get("items") or {}
    for k, r in out.items():
        if (vx.get(k) or {}).get("genre") in FIELD_GENRES:
            r["field"] = True
    return list(out.values())


def ident(r, tr):
    """줄 → (id, handle, name, url). YouTube 는 vid_channel 로 채널 id."""
    plat, acc = r["platform"], r["account"]
    if plat == "youtube":
        v = yt_vid(r["url"])
        cid, ct = tr.vid.get(v, (None, None)) if v else (None, None)
        return (cid or "", "", ct or acc, f"https://www.youtube.com/channel/{cid}" if cid else "")
    h = acc.lstrip("@").lower()
    base = "https://www.tiktok.com/@" if plat == "tiktok" else "https://www.instagram.com/"
    return (h, "@" + h, acc.lstrip("@"), base + h + ("" if plat == "tiktok" else "/"))


def item(plat, idt, reason, evidence, field, titles):
    cid, handle, name, url = idt
    kids = sum(bool(KIDS.search(t)) for t in titles) * 2 > max(1, len(titles)) or bool(KIDS.search(name))
    return {"platform": plat, "id": cid, "handle": handle, "name": name, "url": url, "reason": reason,
            "evidence": evidence[:EVID], "field": field, "kids": kids}


def keyword_trends(rs, tr):
    by = defaultdict(list)
    for r in rs:
        if r["field"]:
            by[(r["platform"], r["account"].lstrip("@").lower())].append(r)
    picked = defaultdict(list)
    for (plat, _), vids in by.items():
        if len(vids) >= 2:
            picked[plat].append(vids)
    items = []
    for plat, groups in picked.items():
        groups.sort(key=lambda g: (-len(g), -sum(v["views"] for v in g)))
        for g in groups[:PER_PLATFORM]:
            g.sort(key=lambda v: -v["views"])
            wh = sorted({w for v in g for w in v["where"]})
            ev = [{"type": "trend", "from": " · ".join(sorted(v["where"]))[:80], "count": 1, "video_url": v["url"]} for v in g]
            reason = (f"우리 분야(Roblox · 애니 · 게임) 영상을 지난 {DAYS}일 순위 자료에 {len(g)}번 올림"
                      f"({' · '.join(wh[:2])}{' 등' if len(wh) > 2 else ''})")
            items.append(item(plat, ident(g[0], tr), reason, ev, True, [v["title"] for v in g]))
    return items


def ip_list():
    """지금 뜨는 IP: ip_explain 항목 + 이번 주 브리프 IP 카드 → [(이름, 분류, 왜, 찾을 낱말들)]."""
    dic = {d["name"]: d for d in (_j(HERE / "ip_dict.json", []) or [])}
    ipx = (_j(REPO / "data" / "ip_explain.json", {}) or {}).get("items") or {}
    names = list(ipx)
    fs = sorted(MARKET.glob("brief_2*.json"))
    for sec in ((_j(fs[-1], {}) or {}).get("sections") or []) if fs else []:
        if sec.get("key") == "ip":
            for p in sec.get("platforms") or []:
                names += [it.get("title") for it in p.get("items") or [] if it.get("title")]
    out = []
    for n in dict.fromkeys(names):
        d = dic.get(n, {})
        keys = d.get("keys") or [n]
        exact = {k[1:].lower() for k in keys if k.startswith("=")}
        sub = {norm(k) for k in keys if not k.startswith("=") and len(norm(k)) >= 4}
        if not exact and not sub:
            continue
        x = ipx.get(n) or {}
        out.append((n, d.get("cat") or x.get("cat") or "", str(x.get("why") or ""), exact, sub))
    return out


def keyword_ip(rs, tr):
    acc = {}
    for name, cat, why, exact, sub in ip_list():
        hits = defaultdict(list)
        for r in rs:
            t = r["title"]
            if (exact & tokens(t)) or any(s in norm(t) for s in sub):
                hits[(r["platform"], r["account"].lstrip("@").lower())].append(r)
        top = sorted(hits.items(), key=lambda kv: (-len(kv[1]), -sum(v["views"] for v in kv[1])))[:PER_IP]
        for key, vids in top:
            vids.sort(key=lambda v: -v["views"])
            a = acc.setdefault(key, {"r": vids[0], "ips": [], "titles": [], "field": False})
            a["ips"].append((name, cat, why, len(vids), vids[0]["url"]))
            a["titles"] += [v["title"] for v in vids]
            a["field"] = a["field"] or cat in FIELD_GENRES or any(v["field"] for v in vids)
    items = []
    for (plat, _), a in acc.items():
        a["ips"].sort(key=lambda x: -x[3])
        n, cat, why, cnt, _ = a["ips"][0]
        more = f" 외 {len(a['ips']) - 1}개 IP" if len(a["ips"]) > 1 else ""
        why_s = re.split(r"(?<=[.。!?])\s|요\.\s?", why)[0][:60] if why else ""
        reason = f"지금 뜨는 '{n}'({cat or 'IP'}) 영상을 우리가 모은 순위에 {cnt}번 올림{more}" + (f" · 뜨는 까닭: {why_s}" if why_s else "")
        ev = [{"type": "ip", "from": f"{i[0]}({i[1]})" if i[1] else i[0], "count": i[3], "video_url": i[4]} for i in a["ips"]]
        items.append(item(plat, ident(a["r"], tr), reason, ev, a["field"], a["titles"]))
    items.sort(key=lambda x: -sum(e["count"] for e in x["evidence"]))
    return items


def write(source, items, day):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{source}_{day}.json"
    doc = {"source": source, "made_at": datetime.now(KST).isoformat(timespec="seconds"), "items": items}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def run():
    tr = Tracker()
    rs = rows(tr)
    day = datetime.now(KST).strftime("%Y-%m-%d")
    a = keyword_trends(rs, tr)
    b = keyword_ip(rs, tr)
    write("keyword_trends", a, day)
    write("keyword_ip", b, day)
    noid = sum(1 for x in a + b if not x["id"])
    log(f"영상 줄 {len(rs)} · keyword_trends {len(a)} · keyword_ip {len(b)} · YouTube id 못 찾음 {noid}")
    return len(a), len(b)


if __name__ == "__main__":
    n1, n2 = run()
    print(f"keyword_trends {n1}곳 · keyword_ip {n2}곳")
