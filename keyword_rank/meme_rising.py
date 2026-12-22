#!/usr/bin/env python3
"""새로 퍼지는 밈 키워드 → data/market/meme_rising.json (2026-12-16 · 사용자 승인)

- 이미 모은 제목 · 해시태그만 읽음(계정 추적 DB 읽기 전용 · data/market · market_ext). 새 수집 · API · Apify 0.
- 말 = 해시태그(정규화) + 제목 속 띄어 쓴 같은 말('me core' = '#mecore' = 'me-core').
- rising: 올린 날 7일 안 서로 다른 계정 5+ · 계정 비중이 앞 4주의 3배+
  new   : 7일 안 계정 2+ · 영상 3+ (앞 4주 계정 1 이하) 또는 좋아요 · 추천 피드에 새로 나온 말(7일 활동이 없으면 안 들어감 · 12/21)
  back  : 처음 본 지 45일이 넘었는데 7일 계정 5+ 로 다시 퍼지는 말 · 45일 넘은 말이 그보다 약하면 '새로'가 아니라 뺌
- 12/21 공신력: 줄마다 evidence(근거 숫자) · confidence(high · medium · low) · 뜻 검사의 kind(meme 만 화면) · 예시 영상은 제목 · 태그에 그 말이 실제로 있는 것만
- 뜻 한 줄 + 밈인지: 맥 claude -p · 하루 1번 · 아직 안 물은 위 10개만. 결과는 history/meme_rising.json 에 기억.
- 우리 팀은 세지도 싣지도 않음. 좋아요 · 피드 출처는 세는 데만 쓰고 파일에 싣지 않음.
CLI: --dry(올리지 않음 · 후보 출력) --judge N(이번에 물을 개수 · 되짚기용) --no-ask
"""
import argparse
import glob
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import ad_filter
import china_explain as cx
from recall_hashtag import noise

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
DB = ROOT / "account_tracker" / "data" / "tracker.db"
EXT = ROOT / "market_ext"
STATE = HERE / "history" / "meme_rising.json"
LOG = HERE / "history" / "meme_rising.log"
OUT = "data/market/meme_rising.json"
THUMBS = "data/market/meme_thumbs"
ASK_PER_DAY = 10
KEEP = 20
TODAY = datetime.now().date()
ADS = ad_filter.known()

COMMON = set("""shorts short shortvideo shortsfeed ytshorts youtubeshorts youtube tiktok instagram reels reel explore explorepage
funny meme memes memez comedy humor anime edit edits animation animated art artist oc drawing cartoon game games gaming gamer
roblox minecraft video videos music song dance trend trends trending cosplay movie film cute love cat cats dog dogs food asmr
relatable lol pov storytime story foryou fy fypage new challenge tutorial diy satisfying football soccer news shitpost shipost
christmas xmas halloween newyear 2026 2027 2025 capcut ai aiart aivideo manga webtoon comic kpop bts music official trailer
part1 part2 part3 ep1 episode live stream vlog asian girl boy kids family baby couple school life funnyvideo funnyvideos""".split())
TAG_RE = re.compile(r"[#＃]([^\s#＃@,.!?;:()\[\]{}\"'“”‘’、。！？，…|/\\<>]+)")


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def norm(s):
    s = unicodedata.normalize("NFKC", str(s)).lower()
    s = "".join(ch for ch in s if ch.isalnum())
    return re.sub(r"([^\d])\1{2,}", r"\1", s)  # mecoreee = mecore


def team(*names):
    return any("ghs" in str(n or "").lower() for n in names)


def day_of(platform, vid, published):
    p = str(published or "")
    if re.match(r"20\d\d-\d\d-\d\d", p):
        try:
            return date.fromisoformat(p[:10])
        except ValueError:
            pass
    if platform == "tiktok" and str(vid).isdigit() and len(str(vid)) >= 18:
        d = datetime.fromtimestamp(int(vid) >> 32, timezone.utc).date()
        if date(2016, 1, 1) < d <= TODAY:
            return d
    return None


def vid_of(platform, url):
    u = str(url or "")
    pat = {"tiktok": r"/(?:video|photo)/(\d+)", "youtube": r"(?:v=|shorts/|youtu\.be/)([\w-]{11})",
           "instagram": r"/(?:p|reel|reels)/([\w-]+)"}.get(platform)
    m = re.search(pat, u) if pat else None
    return m.group(1) if m else ""


class Pool:
    def __init__(self):
        self.v = {}
        self.own = set()

    def add(self, platform, url=None, vid=None, account=None, title="", tags=None, published=None,
            views=None, thumb="", own=False, signal=False):
        platform = str(platform or "").lower()
        if platform not in ("youtube", "tiktok", "instagram"):
            return
        vid = vid_of(platform, url) or str(vid or "")
        if not vid:
            return
        k = (platform, vid)
        if own or team(account):
            self.own.add(k)
            return
        if f"{platform}:{vid}" in ADS:  # 광고 추정은 세지도 싣지도 않음
            return
        if not url:
            if platform == "youtube":
                url = f"https://www.youtube.com/watch?v={vid}"
            elif platform == "tiktok" and str(account or "").startswith("@"):
                url = f"https://www.tiktok.com/{account}/video/{vid}"
        r = self.v.setdefault(k, {"platform": platform, "id": vid, "url": "", "account": "", "title": "", "tags": set(),
                                  "day": None, "views": None, "thumb": "", "signal": False})
        r["url"] = r["url"] or url or ""
        a = str(account or "").lstrip("@").strip().lower()
        r["account"] = r["account"] or a
        if len(str(title or "")) > len(r["title"]):
            r["title"] = str(title)
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except ValueError:
                tags = None
        for t in (tags or []) if isinstance(tags, list) else []:
            r["tags"].add(str(t))
        r["day"] = r["day"] or day_of(platform, vid, published)
        if isinstance(views, (int, float)) and views > (r["views"] or 0):
            r["views"] = int(views)
        r["thumb"] = r["thumb"] or (thumb if str(thumb or "").startswith("http") else "")
        r["signal"] = r["signal"] or signal


def load_pool():
    p = Pool()
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    for r in c.execute("select platform,video_id,coalesce(channel_id,channel),title,url,thumb,published,views,tags,own from at_videos where published>=?",
                       (str(TODAY - timedelta(days=75)),)):
        p.add(r[0], r[4], r[1], r[2], r[3], r[8], r[6], r[7], r[5], own=bool(r[9]))
    # 옛 영상이라도 최근 신호와 짝지을 '다른 영상 1개'로는 씀
    for r in c.execute("select platform,video_id,coalesce(channel_id,channel),title,url,thumb,published,views,tags,own from at_videos where published<? and (title like '%#%' or tags like '[%')",
                       (str(TODAY - timedelta(days=75)),)):
        p.add(r[0], r[4], r[1], r[2], r[3], r[8], r[6], r[7], r[5], own=bool(r[9]))
    for r in c.execute("""select v.video_id,v.channel_id,v.title,v.published,v.tags,coalesce(ch.own,0),
                          (select max(views) from video_daily d where d.video_id=v.video_id)
                          from videos v left join channels ch on ch.channel_id=v.channel_id"""):
        p.add("youtube", None, r[0], r[1], r[2], r[4], r[3], r[6], own=bool(r[5]))
    for r in c.execute("""select v.video_id,v.handle,v.title,v.published,v.url,coalesce(a.own,0),
                          (select max(views) from tt_video_daily d where d.video_id=v.video_id)
                          from tt_videos v left join tt_accounts a on a.handle=v.handle"""):
        p.add("tiktok", r[4], r[0], r[1], r[2], None, r[3], r[6], own=bool(r[5]))
    for r in c.execute("""select m.handle,m.caption,m.published,m.url,coalesce(a.own,0),
                          (select max(views) from ig_media_daily d where d.media_id=m.media_id)
                          from ig_media m left join ig_accounts a on a.handle=m.handle"""):
        p.add("instagram", r[3], None, r[0], r[1], None, r[2], r[5], own=bool(r[4]))
    for r in c.execute("select caption,published,url from ig_tag_media"):
        p.add("instagram", r[2], None, None, r[0], None, r[1])
    since = str(TODAY - timedelta(days=7))
    for r in c.execute("select platform,video_id,url,title,channel,coalesce(own,0),src,added_at from video_seed"):
        sig = r[6] == "tt_like" and str(r[7]) >= since      # yt_like 는 12/15 에 옛것을 한꺼번에 넣어서 신호로 안 씀
        p.add(r[0], r[2], r[1], r[4], r[3], None, None, own=bool(r[5]), signal=sig)
    c.close()

    for f in sorted(glob.glob(str(EXT / "my_lists_20*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        sig = str(d.get("date", "")) >= since
        for x in (d.get("youtube") or {}).get("likes_new") or []:
            p.add("youtube", None, x.get("id"), x.get("ch"), x.get("title", ""), signal=sig)
        for key in ("likes_new", "favorites_new"):
            for x in (d.get("tiktok") or {}).get(key) or []:
                p.add("tiktok", x.get("url"), None, x.get("author"), x.get("title", ""), signal=sig)
    for f in sorted(glob.glob(str(EXT / "feed_recs_20*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        sig = str(d.get("read_at", ""))[:10] >= since
        for x in d.get("items") or []:
            p.add(x.get("platform"), x.get("url"), x.get("id"), x.get("author"), x.get("title", ""), x.get("tags"),
                  x.get("published"), x.get("views"), signal=sig)

    for f in sorted(glob.glob(str(REPO / "data/market/*.json"))):
        name = Path(f).name
        if not re.match(r"(today_youtube|vosscore_|buzzlytics_|month_|tt_reread|tt_refresh|chartslist_)", name):
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except ValueError:
            continue
        rows = d.get("items") or d.get("videos") or []
        rows = list(rows.values()) if isinstance(rows, dict) else rows
        plat = d.get("platform") or ("tiktok" if name.startswith("tt_") else "youtube")
        for x in rows:
            if not isinstance(x, dict):
                continue
            p.add(x.get("platform") or plat, x.get("url"), x.get("id"),
                  x.get("account") or x.get("author") or x.get("channelId") or x.get("channel"),
                  x.get("title") or x.get("desc") or "", x.get("tags"), x.get("published") or x.get("posted"),
                  x.get("views"), x.get("thumb") or "", own=bool(x.get("own")))
    for k in p.own:
        p.v.pop(k, None)
    return list(p.v.values())


FLAGS = HERE / "history" / "meme_flagged.json"  # 사용자가 메모로 짚은 말 장부(근거 부족 · 통과 · 7일 뒤 재확인)


def load_flags():
    """사용자가 레퍼런스 메모로 짚은 말(12/21 · 계정 추적 세션이 market_ext/memo_terms.json 에 남김 · 없으면 빈 것).
    돌려주는 값 = {norm(말): 보여 줄 말}. 메모 글(memo_excerpt)은 공개 파일에 절대 안 넣어요."""
    try:
        d = json.loads((EXT / "memo_terms.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for x in (d.get("terms") if isinstance(d, dict) else d) or []:
        if not isinstance(x, dict) or team(x.get("video"), x.get("account")):
            continue
        n = norm(x.get("term") or "")
        if 4 <= len(n) <= 30 and not n.isdigit():
            out.setdefault(n, " ".join(str(x["term"]).split())[:40])
    return out


def save_flags(rows):
    """장부: {key: {term, status(근거 부족|통과), first_flagged, checked_at, recheck_at}} · 7일 뒤 한 번 더 확인."""
    try:
        old = json.loads(FLAGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    new = {}
    for k, (term, ok) in rows.items():
        o = old.get(k, {})
        st = "기준 통과" if ok else "근거 부족"
        keep = o.get("status") == st and o.get("recheck_at")
        new[k] = {"term": term, "status": st, "first_flagged": o.get("first_flagged") or str(TODAY), "checked_at": str(TODAY),
                  "recheck_at": (o["recheck_at"] if keep else str(TODAY + timedelta(days=7)))}
    for k, o in old.items():  # 이번에 메모 파일에서 사라진 말도 장부는 남김
        new.setdefault(k, o)
    FLAGS.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")


def terms_of(vids, extra=()):
    """(말 → 영상 목록, 말 → 본 표기 Counter) · extra = 사용자가 짚은 말(제목 안 2~3낱말 이어붙임에서도 찾음)"""
    vocab = Counter()
    raw = []
    for v in vids:
        hs = {}
        for t in list(TAG_RE.findall(v["title"])) + list(v["tags"]):
            n = norm(t)
            if 4 <= len(n) <= 30 and not n.isdigit():
                hs.setdefault(n, re.sub(r"\s+", " ", unicodedata.normalize("NFKC", t).lower()).strip())
        raw.append(hs)
        vocab.update(hs.keys())
    by, forms = defaultdict(list), defaultdict(Counter)
    for v, hs in zip(vids, raw):
        found = dict(hs)
        words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", TAG_RE.sub(" ", v["title"])).lower())
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                j = "".join(words[i:i + n])
                if ((j in vocab and 5 <= len(j) <= 30) or (j in extra)) and len(j) <= 30:
                    found.setdefault(j, " ".join(words[i:i + n]))
        for t, form in found.items():
            by[t].append(v)
            forms[t][form] += 1
    return by, forms


def ext_vocab():
    """바깥 순위 · 외부 해시태그 목록(이미 받아 둔 vosscore · buzzlytics · chartslist · spytrend)에 나온 말 모음(글자 맞춰 보기 · 새 호출 0)."""
    voc = set()
    cut = str(TODAY - timedelta(days=30))
    for f in sorted(glob.glob(str(REPO / "data/market/*.json"))):
        name = Path(f).name
        m = re.match(r"(vosscore_|buzzlytics_|chartslist_|spytrend_)", name)
        dm = re.search(r"(20\d\d-\d\d-\d\d)", name)
        if not m or (dm and dm.group(1) < cut):
            continue
        try:
            d = json.load(open(f, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stack = [d]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                for k, v in o.items():
                    if isinstance(v, str) and k in ("title", "desc", "caption", "tag", "hashtag", "name", "term", "text"):
                        for t in TAG_RE.findall(v):
                            voc.add(norm(t))
                        words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", TAG_RE.sub(" ", v)).lower())
                        for n in (2, 3):
                            for i in range(len(words) - n + 1):
                                voc.add("".join(words[i:i + n]))
                        if k in ("tag", "hashtag", "term"):
                            voc.add(norm(v))
                    elif isinstance(v, list) and k in ("tags", "hashtags"):
                        voc.update(norm(x) for x in v if isinstance(x, str))
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(o, list):
                stack.extend(x for x in o if isinstance(x, (dict, list)))
    voc.discard("")
    return voc


def ip_names():
    out = set()
    try:
        d = json.load(open(REPO / "data/market/ip_summary.json", encoding="utf-8"))
        out |= {norm(k) for k in d.get("items") or {}}
    except (OSError, ValueError):
        pass
    return out


def candidates():
    vids = load_pool()
    flags = load_flags()
    by, forms = terms_of(vids, set(flags))
    d7, d35, d60 = TODAY - timedelta(days=7), TODAY - timedelta(days=35), TODAY - timedelta(days=60)

    def accounts(rows):
        return {(r["platform"], r["account"]) for r in rows if r["account"]}

    tot7 = len(accounts([v for v in vids if v["day"] and v["day"] > d7])) or 1
    totp = len(accounts([v for v in vids if v["day"] and d35 < v["day"] <= d7])) or 1
    ips = ip_names()
    try:
        tindex = json.load(open(REPO / "data/market/thumbs_index.json", encoding="utf-8"))["items"]
    except (OSError, ValueError, KeyError):
        tindex = {}
    out = []
    extv = ext_vocab()
    seen_flag = {}  # 짚은 말 → (보여 줄 말, 기준 통과 여부)
    for t, rows in by.items():
        if t in COMMON or t in ips or noise(t):
            continue
        last7 = [r for r in rows if r["day"] and r["day"] > d7]
        prev = [r for r in rows if r["day"] and d35 < r["day"] <= d7]
        a7, ap = len(accounts(last7)), len(accounts(prev))
        sig = [r for r in rows if r["signal"]]
        ratio = (a7 / tot7) / (max(ap, 1) / totp)
        older = [r for r in rows if r["day"] and r["day"] <= d35]
        ao = len(accounts(older))
        days_all = [r["day"] for r in rows if r["day"]]
        first_all = min(days_all) if days_all else None
        old = bool(first_all and (TODAY - first_all).days > 45)  # 처음 본 지 45일 넘음 → '새로'가 아님
        v7 = len(last7)
        flagged = t in flags
        if flagged:  # 판정 기준은 그대로(7일 계정 2+ · 영상 3+) · 짚었다는 이유로 통과시키지 않음
            seen_flag[t] = (flags[t], a7 >= 2 and v7 >= 3)
        if flagged and a7 >= 2 and v7 >= 3 and not (a7 >= 5 and ratio >= 3):
            tier = "back" if old and a7 >= 5 else "new"
        elif a7 >= 5 and ratio >= 3:
            tier = "back" if old else "rising"
        elif old:
            continue
        elif a7 >= 2 and v7 >= 3 and ((sig and 2 <= len(rows) <= 30 and ap <= 3) or (ap <= 1 and ao <= 2)):
            tier = "new"
        else:
            continue
        recent = [r["day"] for r in rows if r["day"] and r["day"] > d60]
        ex, seen = [], set()

        def has_term(r, key=t):  # 제목 · 태그에 그 말이 실제로 들어 있는 영상만(12/21 검증)
            return key in {norm(x) for x in r["tags"]} or key in norm(r["title"])

        for r in sorted([r for r in rows if r["url"] and r["title"].strip() and has_term(r)],
                        key=lambda r: (not (r["day"] and r["day"] > d35), -(r["views"] or 0))):
            if r["account"] and r["account"] in seen:
                continue
            seen.add(r["account"])
            if r["platform"] == "youtube":
                thumb = f"https://i.ytimg.com/vi/{r['id']}/mqdefault.jpg"
            else:  # TikTok · IG 그림 주소는 며칠이면 만료 → 우리 사본이 있을 때만
                thumb = (tindex.get(r["url"]) or {}).get("img") or ""
            ex.append({"platform": r["platform"], "url": r["url"], "title": " ".join(r["title"].split())[:160],
                       "views": r["views"], "thumb": thumb})
            if len(ex) == 3:
                break
        if not ex:
            continue
        fs = [f for f, _ in forms[t].most_common(6)]
        spaced = [f for f in fs if " " in f]
        top = max((r["views"] or 0) for r in rows)
        pv = len(prev)
        growth = round((v7 / 7) / (pv / 28), 1) if pv else None  # 앞 4주 하루 평균 대비 배수(앞 4주 영상이 없으면 모름)
        in_ext = t in extv
        conf = "high" if (tier == "rising" and (a7 >= 8 or in_ext)) else \
            "medium" if (tier in ("rising", "back") or a7 >= 3) else "low"
        evidence = {"accounts_7d": a7, "videos_7d": v7, "growth": growth,
                    "platforms": dict(Counter(r["platform"] for r in last7)),
                    "first_seen": str(first_all) if first_all else "", "last_seen": str(max(days_all)) if days_all else "",
                    "in_external": in_ext}
        if flagged:
            evidence["user_flagged"] = True  # 사용자가 레퍼런스 메모로 짚은 말(화면 알약 '내가 짚음') · 기준을 채운 경우만
        out.append({"key": t, "term": spaced[0] if spaced else fs[0], "variants": fs, "tier": tier,
                    "evidence": evidence, "confidence": conf,
                    "first_seen": str(first_all) if first_all else "", "accounts_7d": a7, "videos_7d": len(last7),
                    "videos": len(rows), "examples": ex, "_sig": len(sig), "_ratio": round(ratio, 1), "_top": top,
                    "_titles": [" ".join(r["title"].split())[:180] for r in sorted(rows, key=lambda r: -(r["views"] or 0)) if r["title"]][:6]})
    # 순서: rising(계정 많은 순) → 좋아요·피드에 나온 new → 나머지 new(계정 많은 순 · 조회 큰 순)
    for n, term in flags.items():  # 아직 자료에 없는 짚은 말도 장부에는 '근거 부족'
        seen_flag.setdefault(n, (term, False))
    if flags:
        save_flags(seen_flag)
    out.sort(key=lambda c: (not c["evidence"].get("user_flagged"), c["tier"] != "rising", not c["_sig"], -c["accounts_7d"] if not c["_sig"] else 0, -c["_top"]))
    # 같은 영상 묶음에서 같이 나온 태그 여러 개는 첫 말 하나로
    kept, used = [], []
    for c in out:
        urls = {e["url"] for e in c["examples"]}
        if any(urls == u for u in used):
            continue
        used.append(urls)
        kept.append(c)
    return kept, len(vids)


PROMPT = """아래는 쇼츠 · TikTok · 릴스 제목과 해시태그에서 요즘 새로 보이는 말 후보야. 우리는 애니메이션 쇼츠 기획팀이고, 따라 만들 수 있는 **밈 · 영상 유행 형식 이름**을 찾고 있어.
각 말에 대해 제목 근거 안에서만 판단해.
- kind: 각 말마다 아래 '근거 숫자'(최근 7일에 그 말을 쓴 서로 다른 계정 수 · 영상 수)를 **1순위 근거**로 봐: 여러 계정이 최근에 같은 말 · 문구 · 장면 · 포맷을 따라 하고 있는가?
  "meme" = 여러 계정이 같은 말 · 문구 · 장면 · 포맷을 따라 하는 유행(챌린지 · 반복되는 영상 틀 · 유행 문구 · ~core 태그 · 같은 노래에 맞춘 같은 안무/커버 유행 포함). 근거 숫자에서 계정이 여러 곳이면 meme 쪽으로 기울여.
  "format" = 한 계정이 자기 영상에 쓰는 장르 · 편집 방식 이름(typography · vlog 같은 것 · 따라 하는 확산이 없음).
  "generic" = 평범한 낱말 · 뉴스 · 사건 · 사람/채널 이름 · 작품/게임/IP 이름 단독 · 노래 제목만 · 노출용 태그.
  밈인지 근거가 약하면 meaning 을 "확실하지 않음" 으로 쓰고 kind 는 가장 가까운 것으로.
- meaning: 그 말이 어떤 영상에 붙는지 쉬운 한국어 한 줄(60자 안 · 비유 없음). 제목만으로 모르면 "확실하지 않음". 지어내지 마.
JSON 배열만 답해: [{{"i":0,"kind":"meme","meaning":"..."}}]

{items}"""


def ask(batch):
    items = "\n".join(json.dumps({"i": i, "말": c["term"], "표기": c["variants"], "근거 숫자": f"최근 7일 계정 {c['accounts_7d']}곳 · 영상 {c['videos_7d']}개 · 앞 4주 대비 {c['evidence']['growth'] if c['evidence']['growth'] is not None else '모름'}배",
                          "제목들": c["_titles"]}, ensure_ascii=False)
                      for i, c in enumerate(batch))
    with tempfile.TemporaryDirectory() as tmp:  # 상위 폴더 CLAUDE.md 를 읽지 않게 빈 폴더에서
        r = subprocess.run([cx.CLAUDE, "-p", "--model", cx.MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=PROMPT.format(items=items), capture_output=True, text=True, timeout=600, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    m = re.search(r"\[.*\]", res.get("result", ""), re.S)
    out = {}
    for x in json.loads(m.group(0)) if m else []:
        i = x.get("i")
        kind = x.get("kind") if x.get("kind") in ("meme", "format", "generic") else ("meme" if x.get("meme") is True else None)
        if isinstance(i, int) and 0 <= i < len(batch) and kind:
            out[batch[i]["key"]] = {"meme": kind == "meme", "kind": kind, "meaning": str(x.get("meaning") or "확실하지 않음")[:120],
                                    "at": str(TODAY), "def": 2}
    return out


TRY_PROMPT = """우리 팀의 영상 주제는 ① Roblox(로블록스) 게임 · 로블록스 애니메이션 쇼츠 ② 애니 · 만화풍 쇼츠 ③ 게임 영상 ④ 스토리형 쇼츠야.
아래는 요즘 퍼지는 밈이야. 각 밈이 위 주제 중 하나와 자연스럽게 이어지면, 그 주제의 영상에 이 밈을 어떻게 써 볼 수 있는지 **쉬운 한국어 한 문장(60자 안 · 비유 없음)** 으로 써.
- 형식: "이 밈은 우리 [주제] 영상에 [이렇게] 써 볼 수 있어요."  [주제] 는 위 네 가지 이름 그대로만 써(특정 채널 · 계정 · 영상 이름을 쓰지 마).
- 억지로 잇지 마. 이어지는 것이 없거나 밈 뜻이 불분명하면 team_try 를 빈 글자("")로 해.
JSON 배열만 답해: [{{"i":0,"team_try":"..."}}]

{items}"""


def ask_try(batch):
    items = "\n".join(json.dumps({"i": i, "말": r["term"], "뜻": r["meaning"]}, ensure_ascii=False) for i, r in enumerate(batch))
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([cx.CLAUDE, "-p", "--model", cx.MODEL, "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=TRY_PROMPT.format(items=items), capture_output=True, text=True, timeout=600, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    m = re.search(r"\[.*\]", res.get("result", ""), re.S)
    out = {}
    for x in json.loads(m.group(0)) if m else []:
        i = x.get("i")
        if isinstance(i, int) and 0 <= i < len(batch):
            t = str(x.get("team_try") or "").strip()[:100]
            out[batch[i]["key"]] = t if t.startswith("이 밈은 우리") else ""
    return out


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as r:
        return r.read(3_000_000)


def add_thumbs(rows):
    """대표 영상 그림 사본(thumb_local). 이미 받은 것은 다시 안 받음 · 못 받으면 칸 없이 둠."""
    d = REPO / THUMBS
    d.mkdir(parents=True, exist_ok=True)
    ytdlp_fail = 0
    for r in rows:
        for e in r["examples"]:
            t = e.get("thumb") or ""
            if t.startswith("thumbs/") and (REPO / "data/market" / t).is_file():
                e["thumb_local"], e["thumb"] = "data/market/" + t, ""
                continue
            name = hashlib.sha1(e["url"].encode()).hexdigest()[:16] + ".jpg"
            path = d / name
            if not path.is_file():
                try:
                    if e["platform"] == "youtube":
                        src = t
                    elif e["platform"] == "tiktok":  # 공식 oEmbed(키 없음 · 공개)
                        time.sleep(3)
                        src = json.loads(_get("https://www.tiktok.com/oembed?url=" + urllib.parse.quote(e["url"], safe=""))).get("thumbnail_url")
                        if not src:  # oEmbed 에 그림이 없는 영상 → yt-dlp 로 주소만(쿠키 없음 · 2번 실패하면 이번엔 그만)
                            if ytdlp_fail >= 2:
                                continue
                            y = subprocess.run(["yt-dlp", "--no-warnings", "--skip-download", "--print", "thumbnail", e["url"]],
                                               capture_output=True, text=True, timeout=60)
                            src = y.stdout.strip() if y.returncode == 0 else ""
                            ytdlp_fail += not src.startswith("http")
                            if not src.startswith("http"):
                                continue
                    else:  # Instagram: 계정 추적이 받아 둔 사본
                        src = None
                        c = sqlite3.connect(f"file:{HERE.parent}/account_tracker/data/tracker.db?mode=ro", uri=True)
                        row = c.execute("select thumb_file from ig_media where url=? and thumb_file != ''", (e["url"],)).fetchone()
                        c.close()
                        local = HERE.parent / "account_tracker/data/thumbs" / row[0] if row else None
                        if not local or not local.is_file():
                            continue
                    b = _get(src) if src else local.read_bytes()
                    if len(b) < 4096 or not b.startswith(b"\xff\xd8"):
                        continue
                    path.write_bytes(b)
                except Exception:  # noqa: BLE001
                    continue
            e["thumb_local"] = f"{THUMBS}/{name}"
    return rows


def publish(rows):
    text = json.dumps(rows, ensure_ascii=False, indent=1) + "\n"
    lock = cx.lock_wait(1800)
    if not lock:
        log("잠금을 못 잡아 다음 회차에 올림")
        return False
    try:
        cx.git(REPO, "pull", "--rebase", "--autostash")
        add_thumbs(rows)
        text = json.dumps(rows, ensure_ascii=False, indent=1) + "\n"
        path = REPO / OUT
        if path.exists() and path.read_text(encoding="utf-8") == text:
            log("바뀐 것 없음")
            return True
        path.write_text(text, encoding="utf-8")
        cx.git(REPO, "add", OUT, THUMBS)
        r = cx.git(REPO, "commit", "-m", f"market: 새로 퍼지는 밈 {len(rows)}개({datetime.now():%m-%d %H:%M})", "--", OUT, THUMBS)
        if r.returncode:
            log("commit 실패")
            return False
        cx.git(REPO, "pull", "--rebase", "--autostash")
        r = cx.git(REPO, "push")
        log(f"push rc {r.returncode}")
        return r.returncode == 0
    finally:
        lock.close()


def run(dry=False, judge=None, no_ask=False):
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {"asked_on": "", "terms": {}}
    cands, n = candidates()
    log(f"영상 {n}개 · 후보 {len(cands)}개(rising {sum(c['tier'] == 'rising' for c in cands)})")
    if not no_ask and (judge or st.get("asked_on") != str(TODAY)):
        def need(c):  # 처음 · kind 가 없는 옛 답(12/21 이전) · 뜻이 '확실하지 않음'이었던 말(하루 한도 안에서 다음 날 다시)
            v = st["terms"].get(c["key"])
            return v is None or v.get("def") != 2 or (v["meaning"].startswith("확실하지 않음") and v.get("at") != str(TODAY))

        todo = [c for c in cands if need(c)][:judge or ASK_PER_DAY]
        for s in range(0, len(todo), 10):
            try:
                got = ask(todo[s:s + 10])
            except Exception as e:  # noqa: BLE001  사용량 · 시간 초과면 다음 날 다시 · 기존 파일은 그대로
                log(f"뜻 묻기 멈춤: {type(e).__name__}")
                break
            st["terms"].update(got)
            st["asked_on"] = str(TODAY)
            STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    rows = []
    for c in cands:
        v = st["terms"].get(c["key"])
        # 화면에는 kind=meme 만 · 뜻이 '확실하지 않음'이면 뺌(장부에는 남아 다음 날 다시 물음 · format · generic 은 다시 묻지 않음)
        # 12/21 ㉮ 근거 있는 것만: 확신 high · medium 이거나 tier back(다시 퍼짐). low(지켜보는 중)는 파일에 안 넣음
        if v and v.get("kind") == "meme" and not v["meaning"].startswith("확실하지 않음") \
                and (c["confidence"] in ("high", "medium") or c["tier"] == "back" or c["evidence"].get("user_flagged")):
            rows.append({"key": c["key"], "term": c["term"], "variants": c["variants"], "tier": c["tier"], "kind": "meme", "meaning": v["meaning"],
                         "confidence": c["confidence"], "evidence": c["evidence"],
                         "first_seen": c["first_seen"], "accounts_7d": c["accounts_7d"], "videos_7d": c["videos_7d"],
                         "videos": c["videos"], "examples": c["examples"]})
    rank = {"high": 0, "medium": 1, "low": 2}
    rows.sort(key=lambda r: rank[r["confidence"]])  # 같은 확신 안에서는 원래 순서(rising · 신호 · 계정 많은 순)
    rows = rows[:KEEP]
    if not no_ask and not dry:  # ㉯ '우리 팀 해보기' 한 줄(하루 10개 안 · 처음 한 번만 물음 · 이어지는 것이 없으면 줄 없음)
        todo = [r for r in rows if "try_at" not in st["terms"].get(r["key"], {})][:ASK_PER_DAY]
        if todo:
            try:
                got = ask_try(todo)
                for k, t in got.items():
                    st["terms"][k]["team_try"] = t
                    st["terms"][k]["try_at"] = str(TODAY)
                STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                log(f"팀 해보기 묻기 멈춤: {type(e).__name__}")
    for r in rows:
        t = st["terms"].get(r.pop("key"), {}).get("team_try")
        if t:
            r["team_try"] = t
    if dry:
        for c in cands[:40]:
            print(c["tier"], c["term"], c["accounts_7d"], c["videos"], "신호" if c["_sig"] else "", c["_ratio"], st["terms"].get(c["key"], ""))
        i = next((i for i, c in enumerate(cands) if c["key"] == "mecore"), None)
        print("mecore 위치:", i, cands[i] if i is not None else None)
    else:
        publish(rows)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--judge", type=int)
    ap.add_argument("--no-ask", action="store_true")
    a = ap.parse_args()
    run(a.dry, a.judge, a.no_ask)
