#!/usr/bin/env python3
"""Instagram 계정 나라 추정 → data/market/ig_country.json (총괄 지시 · 사용자 12/8 '인스타에도 국가 추가' · 비용 0 · API 0)

계정마다 처음 걸리는 신호 하나로 정해요(근거 why · 확신 conf):
  ① HypeAuditor 나라별 TOP 계정 목록에 있음(높음)
  ② 소개글 · 이름의 국기 이모지 · 나라 · 도시 이름(높음)
  ③ 계정 추적 ig_account_profile(소개글 + 최근 게시물 캡션)의 글자 비율(보통)
  ④ 그 게시물 하나의 캡션 글자(낮음)
  ⑤ 모르면 c = null
글자 규칙: 한글 → KR · 가나 → JP · 포르투갈어 → BR · 영어 → US(영국식 표기 · UK · London · £ 이면 GB) · 그 밖 말(스페인어 · 인니어 · 태국어 …) → 기타.
결과: {version, updated, rule, accounts:{계정:{c, why, conf, at}}, posts:{게시물 주소:{c, why, conf, account}}, topics:{주제:{c, share, n}}, summary}
  · 이번 달 TOP · Spytrend 처럼 계정 이름이 없는 줄은 posts 로(캡션 글자 · 낮음) · 대시보드는 줄 주소(posts) → 계정(accounts) 순으로 붙여요.
  · 계정 결과는 30일 동안 그대로(그 뒤 다시 봄) · 소개 원문은 올리지 않음(나라 · 근거 낱말만).
"""
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
MARKET = REPO / "data" / "market"
OUT = MARKET / "ig_country.json"
PROFILE = ROOT / "account_tracker" / "data" / "ig_account_profile.json"
TRACKER = ROOT / "account_tracker" / "data" / "tracker.db"
KEEP_DAYS = 30

FLAGS = {"🇺🇸": "US", "🇰🇷": "KR", "🇯🇵": "JP", "🇧🇷": "BR", "🇬🇧": "GB", "🏴󠁧󠁢󠁥󠁮󠁧󠁿": "GB"}
PLACES = [
    (r"\b(korea|seoul|busan)\b|대한민국|서울|부산", "KR"), (r"\b(japan|tokyo|osaka)\b|日本|東京|大阪", "JP"),
    (r"\b(brasil|brazil|são paulo|sao paulo|rio de janeiro)\b", "BR"),
    (r"\b(united kingdom|london|manchester|england|scotland)\b|\buk\b", "GB"),
    (r"(germany|deutschland|india|indonesia|turkey|mexico|france|spain|philippines|vietnam|thailand)", "기타"),
    (r"\b(usa|united states|new york|nyc|los angeles|la, ca|miami|texas|chicago|california|florida)\b", "US"),
]
GB_WORDS = re.compile(r"\b(colour|favourite|realise|organise|mum|mate|cheers|innit|£)\b|£", re.I)
PT = re.compile(r"[ãõç]|\b(não|você|vocês|muito|obrigad[oa]|pra|está|também|então|né)\b", re.I)
ES = re.compile(r"[ñ¿¡]|\b(que|el|los|las|para|pero|muy|gracias|está|también)\b", re.I)
ID = re.compile(r"\b(yang|dan|ini|itu|aku|kamu|banget|nggak|gak|sama)\b", re.I)
DE = re.compile(r"\b(der|die|das|und|nicht|ich|von|mit|ist)\b|\u00df", re.I)
EN = re.compile(r"\b(the|and|you|this|that|what|with|for|when|your|my|is|are|i|it|to)\b", re.I)
CC = ("KR", "US", "JP", "BR", "GB")


def jload(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def latest(pat):
    fs = sorted(MARKET.glob(pat))
    return jload(fs[-1], {}) if fs else {}


def by_text(t):
    """글 하나 → (나라, 근거) 또는 (None, None). 기타 = 우리 5개국 밖 말."""
    t = str(t or "")
    if not t.strip():
        return None, None
    hang = len(re.findall(r"[가-힯]", t))
    kana = len(re.findall(r"[぀-ヿ]", t))
    cjk = len(re.findall(r"[一-鿿]", t))
    thai = len(re.findall(r"[฀-๿]", t))
    other = len(re.findall(r"[\u0400-\u04ff\u0600-\u06ff\u0900-\u097f]", t))  # 키릴 · 아랍 · 힌디 글자
    latin = len(re.findall(r"[A-Za-z]", t))
    if hang >= 2 and hang >= kana:
        return "KR", "한글"
    if kana >= 2:
        return "JP", "일본 가나"
    if thai >= 3:
        return "기타", "태국 글자"
    if cjk >= 3:
        return "기타", "한자(중국어)"
    if other >= 3:
        return "기타", "키릴 · 아랍 · 힌디 글자"
    if re.search(r"[\u0131\u015f\u011f\u0130]", t):
        return "기타", "튀르키예어"
    if latin >= 8:
        pt, es, idn, en = len(PT.findall(t)), len(ES.findall(t)), len(ID.findall(t)), len(EN.findall(t))
        if pt >= 2 and pt >= es:
            return "BR", "포르투갈어"
        if es >= 2:
            return "기타", "스페인어"
        if idn >= 1 and idn > en:
            return "기타", "인도네시아어"
        if DE.search(t) and not en:
            return "기타", "독일어"
        if en >= 1:
            return ("GB", "영국식 영어") if GB_WORDS.search(t) else ("US", "영어")
    return None, None


def by_place(t):
    t = str(t or "")
    for f, c in FLAGS.items():
        if f in t:
            return c, f"국기 {f}"
    low = t.lower()
    for pat, c in PLACES:
        m = re.search(pat, low)
        if m:
            return c, f"지명 '{m.group(0)}'"
    return None, None


def build():
    now = datetime.now().isoformat(timespec="minutes")
    old = jload(OUT, {}) or {}
    cut = (datetime.now() - timedelta(days=KEEP_DAYS)).isoformat()
    acc = {k: v for k, v in (old.get("accounts") or {}).items() if v.get("at", "") >= cut and v.get("conf") != "낮음"}
    hype = {}
    for L in (latest("hypeauditor_2*.json").get("lists") or []):
        for it in L.get("items") or []:
            if it.get("username") and L.get("country") in CC:  # 여러 나라 목록에 있으면(유명 계정) 순위가 가장 높은 나라
                u, r = it["username"].lower(), it.get("rank") or 999
                if u not in hype or r < hype[u][1]:
                    hype[u] = (L["country"], r)
    hype = {u: c for u, (c, r) in hype.items()}
    prof = jload(PROFILE, {}) or {}
    # 대상 줄: 이번 달 TOP · Spytrend 릴스(전체 · 한국)
    rows = []
    for v in (latest("month_instagram_*.json").get("videos") or {}).values():
        rows.append(("month", v.get("url"), v.get("account"), v.get("title")))
    sp = latest("spytrend_2*.json")
    for k in ("reels", "reels_kr"):
        for v in ((sp.get(k) or {}).get("items") or []):
            rows.append((f"spytrend_{k}", v.get("url"), v.get("account"), v.get("title") or v.get("card_title")))

    def decide(a):
        a = str(a or "").lstrip("@").lower()
        if not a:
            return None
        if a in acc:
            return acc[a]
        if a in hype:
            e = {"c": hype[a], "why": "HypeAuditor 나라별 TOP 계정", "conf": "높음"}
        else:
            p = prof.get(a) or {}
            c, why = by_place(f"{p.get('name', '')} {p.get('bio', '')}")
            if c:
                e = {"c": c, "why": f"소개 · 이름의 {why}", "conf": "높음"}
            else:
                caps = p.get("captions")
                if isinstance(caps, str):
                    try:
                        caps = json.loads(caps)
                    except ValueError:
                        caps = [caps]
                text = " ".join([str(p.get("bio") or "")] + [str(x) for x in (caps or [])])
                votes = Counter(c for c, _ in (by_text(x) for x in [p.get("bio")] + list(caps or [])) if c)
                if votes:
                    c, n = votes.most_common(1)[0]
                    tot = sum(votes.values())
                    e = {"c": c, "why": f"소개 + 최근 게시물 {tot}개 글자 중 {round(n * 100 / tot)}%", "conf": "보통"} if n * 2 > tot or tot == 1 else None
                else:
                    e = None
                if not e and text.strip():
                    c, why = by_text(text)
                    e = {"c": c, "why": f"소개 · 캡션 전체 글자({why})", "conf": "보통"} if c else None
                if not e:
                    return None
        e["at"] = now
        acc[a] = e
        return e

    posts = {}
    for lst, url, a, title in rows:
        if not url:
            continue
        e = decide(a)
        if e:
            posts[url.rstrip("/")] = {"c": e["c"], "why": e["why"], "conf": e["conf"], "account": str(a).lstrip("@").lower()}
            continue
        if lst == "spytrend_reels_kr":
            posts[url.rstrip("/")] = {"c": "KR", "why": "Spytrend 한국 릴스 목록", "conf": "보통", "account": str(a or "").lstrip("@").lower() or None, "list": lst}
            continue
        c, why = by_text(title)
        if not c:
            c, why = by_place(a)  # 계정 이름의 나라 · 지명(redbullgermany 등)
            why = f"계정 이름 {why}" if c else why
        if not c:
            c2, why2 = by_place(title)
            c, why = (c2, why2) if c2 else (None, None)
        posts[url.rstrip("/")] = {"c": c, "why": f"게시물 캡션 {why}" if c else "캡션이 비었거나 이모지뿐", "conf": "낮음" if c else None,
                                  "account": str(a or "").lstrip("@").lower() or None, "list": lst}
    # 주제(해시태그): 계정 추적이 모은 그 태그 인기 게시물(ig_tag_media)의 계정 나라
    topics = {}
    try:
        import sqlite3
        c = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True)
        hist = jload(REPO / "data" / "keyword_rank" / "history.json", {}) or {}
        snaps = hist.get("snapshots") or []
        tops = [it for k, items in ((snaps[-1].get("lists") or {}) if snaps else {}).items() if k.startswith("instagram") for it in items]
        for it in tops:
            tag = str(it.get("key") or it.get("title") or "").lstrip("#").lower()
            if not tag:
                continue
            rs = c.execute("select null, caption from ig_tag_media where (',' || lower(coalesce(tags,'')) || ',') like ? limit 60",
                           (f"%,{tag},%",)).fetchall()
            v = Counter()
            for h, cap in rs:
                e = decide(h) or {}
                cc = e.get("c") or by_text(cap)[0]
                if cc:
                    v[cc] += 1
            if v:
                cc, n = v.most_common(1)[0]
                topics[str(it.get("title") or tag)] = {"c": cc, "share": round(n * 100 / sum(v.values())), "n": sum(v.values())}
            else:  # 그 태그 게시물 자료가 없으면: 주제 목록 자체가 미국 중심(Apify · 나라 설정 불가)
                topics[str(it.get("title") or tag)] = {"c": "US", "share": None, "n": 0, "why": "주제 목록이 미국 중심(나라 설정 불가) · 태그 게시물 자료 없음", "conf": "낮음"}
        c.close()
    except Exception as e:  # noqa: BLE001
        print("주제 건너뜀:", type(e).__name__)
    month = [p for p in posts.values() if p.get("list") in (None, "month")]
    mk = {u: p for (lst, u0, a, t) in rows if lst == "month" and u0 for u, p in [(u0.rstrip("/"), posts.get(u0.rstrip("/")))] if p}
    cnt = Counter(p["c"] or "모름" for p in mk.values())
    summary = {"month": dict(cnt), "month_unknown_pct": round(cnt.get("모름", 0) * 100 / max(1, len(mk))),
               "conf": dict(Counter(p["conf"] or "모름" for p in mk.values()))}
    doc = {"version": 1, "updated": now,
           "rule": "계정: HypeAuditor 나라 목록(높음) → 소개 · 이름 국기 · 지명(높음) → 소개 + 최근 캡션 글자 비율(보통) / 계정 모름: 게시물 캡션 글자(낮음) · 기타 = 5개국 밖 말",
           "accounts": acc, "posts": posts, "topics": topics, "summary": summary}
    del month
    return doc


def run(write=True):
    doc = build()
    old = jload(OUT, {}) or {}
    same = {k: old.get(k) for k in ("posts", "topics")} == {k: doc.get(k) for k in ("posts", "topics")}
    if write and not same:
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc, not same


if __name__ == "__main__":
    d, ch = run(write="--dry" not in sys.argv)
    print(json.dumps(d["summary"], ensure_ascii=False), "바뀜" if ch else "그대로")
    print("주제:", {k: (v["c"], v["share"]) for k, v in d["topics"].items()})
