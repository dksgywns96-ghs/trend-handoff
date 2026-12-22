#!/usr/bin/env python3
"""바깥 순위 사이트로 모집단 늘리기 (설계서_플랫폼탭 9장) · GitHub Actions 하루 1번 · 비용 0.

- Vosscore Top Lists: https://vosscore.com/en/trends/{tiktok,instagram,youtube}/{today,weekly,monthly}  (Top 50)
  페이지 안에 들어 있는 목록 자료(items)를 읽는다. robots 허용 · 로그인 없음.
- Buzzlytics(Jellyroll): https://jellyroll.dormroomllc.io/data/most-viewed/{tiktok,instagram,youtube}  (주간 Top 20)
  페이지의 표 · ItemList 만 읽는다(robots 가 막은 /api/ 는 부르지 않음).
- 저장: data/market/{source}_{platform}_{period}_{date}.json
        data/market/month_{platform}_{YYYY-MM}.json  (이번 달 누적: 영상 id · 링크 · 계정 · 조회수 최댓값 · 올린 날 · 출처 · 처음/마지막 본 날)
- 한 곳이 실패해도 나머지는 계속하고, 지난 자료는 지우지 않는다. 요청 사이 몇 초 쉰다.
- 우리 팀 계정이 끼면 own=true.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
OUT = Path(os.environ.get("MARKET_DIR") or Path(__file__).resolve().parent / "data" / "market")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PLATFORMS = ["tiktok", "instagram", "youtube"]
VOSS_PERIODS = {"daily": "today", "weekly": "weekly", "monthly": "monthly"}
OWN = {"ghs_korea", "ghs.contents2026", "ghs707x", "ghs_pp", "ghs_dd"}
PAUSE = 4
# 우리 분야(Roblox 애니 쇼츠): 제목 · 해시태그 · 계정에 이 말이 있으면 field=true (참고 표시용)
FIELD = re.compile(r"roblox|robux|anime|animation|animated|cartoon|minecraft|brookhaven|bloxfruit|blox ?fruits|"
                   r"애니|만화|로블록스|마인크래프트|アニメ|ロブロックス|マイクラ|マインクラフト", re.I)


def is_field(*parts):
    return bool(FIELD.search(" ".join(str(p) for p in parts if p)))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml",
                                               "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def num(s):
    """'86.1M' · '891K' · '12,345' → 숫자."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return int(s)
    m = re.match(r"\s*([\d.,]+)\s*([KMB]?)", str(s), re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return int(v * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2).upper()])


def vid_key(platform, url):
    """플랫폼 안에서 같은 영상을 하나로 묶는 키."""
    u = url or ""
    for pat in (r"/video/(\d+)", r"/(?:reel|reels|p)/([\w-]+)", r"/shorts/([\w-]{6,})", r"[?&]v=([\w-]{6,})",
                r"youtu\.be/([\w-]{6,})"):
        m = re.search(pat, u)
        if m:
            return m.group(1)
    return u


def md_date(md):
    """'Dec 2' → 올해(또는 미래면 작년) 날짜."""
    if not md:
        return None
    try:
        now = datetime.now(KST)
        d = datetime.strptime(f"{md} {now.year}", "%b %d %Y").date()
        return (d.replace(year=now.year - 1) if d > now.date() + timedelta(days=1) else d).isoformat()
    except ValueError:
        return None


def account_of(url):
    m = re.search(r"tiktok\.com/@([\w.]+)", url or "") or re.search(r"instagram\.com/([\w.]+)/(?:reel|p)/", url or "")
    return m.group(1) if m else None


def is_own(account):
    return (account or "").lstrip("@").lower() in OWN


# ---------- Vosscore ----------
def vosscore(platform, period):
    h = fetch(f"https://vosscore.com/en/trends/{platform}/{VOSS_PERIODS[period]}")
    s = "".join(json.loads('"' + m + '"') for m in
                re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', h))
    dec = json.JSONDecoder()
    best = []
    for m in re.finditer(r'"items":\[', s):  # 목록이 여러 개면 가장 긴 것(Top 50)
        try:
            arr, _ = dec.raw_decode(s, m.end() - 1)
        except ValueError:
            continue
        if isinstance(arr, list) and arr and isinstance(arr[0], dict) and "playCount" in arr[0] and len(arr) > len(best):
            best = arr
    out = []
    for i, x in enumerate(best, 1):
        url = x.get("originalUrl") or ""
        acc = (x.get("user") or account_of(url) or "").strip() or None
        out.append({"rank": i, "id": vid_key(platform, url), "url": url, "account": acc,
                    "title": (x.get("title") or x.get("caption") or "")[:200], "views": num(x.get("playCount")),
                    "likes": num(x.get("likeCount")), "comments": num(x.get("commentCount")),
                    "posted": (x.get("createdAt") or "")[:10] or None, "own": is_own(acc),
                    "field": is_field(x.get("title"), x.get("caption"), " ".join(x.get("hashtags") or []), acc)})
    return out


THIN = 40  # TikTok 일간이 이 줄 수보다 적으면 한 번 더 읽어 합침(12/16 · 21~50줄로 흔들림)


def topup(items):
    """(합친 목록, 줄 수 기록). 다시 읽기는 한 번만 · 실패(속도 제한 · 차단 포함)면 처음 것 그대로 두고 더 읽지 않음."""
    counts = {"first": len(items), "second": None}
    if len(items) < THIN:
        time.sleep(PAUSE * 5)
        try:
            more = vosscore("tiktok", "daily")
            counts["second"] = len(more)
            seen = {x["id"] for x in items}
            items = items + [x for x in more if x["id"] not in seen]
            items.sort(key=lambda x: -(x.get("views") or 0))
            items = [{**x, "rank": i} for i, x in enumerate(items[:50], 1)]
        except Exception as e:  # noqa: BLE001
            counts["second"] = type(e).__name__
    counts["saved"] = len(items)
    return items, counts


# ---------- Buzzlytics ----------
def buzzlytics(platform):
    h = fetch(f"https://jellyroll.dormroomllc.io/data/most-viewed/{platform}")
    items = []
    for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', h, re.S):
        try:
            j = json.loads(m)
        except ValueError:
            continue
        if j.get("@type") == "ItemList":
            items = j.get("itemListElement") or []
            break
    # 표에서 좋아요 · 올린 날(있으면): 같은 영상 주소가 있는 줄의 글자들
    extra = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        u = re.search(r'href="(https?://[^"]+)"', row)
        if not u:
            continue
        cells = [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        nums = [c for c in cells[1:] if re.fullmatch(r"[\d.,]+[KMB]?", c, re.I)]
        date = next((c for c in cells if re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}", c)), None)
        extra[vid_key(platform, html.unescape(u.group(1)))] = {"likes": num(nums[1]) if len(nums) > 1 else None,
                                                             "posted": md_date(date)}
    out = []
    for x in items:
        url = html.unescape(x.get("url") or "")
        name = html.unescape(x.get("name") or "")
        acc = (re.match(r"@([\w.]+):", name) or [None, None])[1] or account_of(url)
        title = re.sub(r"^@[\w.]+:\s*", "", name)
        views = re.search(r"\(([\d.,]+[KMB]?) views\)\s*$", title)
        title = re.sub(r"\s*\([\d.,]+[KMB]? views\)\s*$", "", title)
        k = vid_key(platform, url)
        ex = extra.get(k, {})
        out.append({"rank": x.get("position"), "id": k, "url": url, "account": acc, "title": title[:200],
                    "views": num(views.group(1)) if views else None, "likes": ex.get("likes"), "comments": None,
                    "posted": ex.get("posted"), "own": is_own(acc),
                    "field": is_field(title, acc)})
    return out


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    tmp.replace(path)


def id_posted(url):
    """올린 날을 영상 번호 · 게시물 코드에서(12/8 · 바깥 사이트가 날짜를 안 줄 때 · 정확 · 비용 0):
    TikTok 영상 번호 앞 32비트 = 유닉스 초 · Instagram 코드 → 미디어 번호 앞 41비트 = 2011-08-24 부터 ms. 한국 시각 날짜."""
    import time as _t
    from datetime import timezone as _tz
    u = str(url or "")
    m = re.search(r"tiktok\.com/@[^/]+/video/(\d{15,20})", u)
    if m:
        ts = int(m[1]) >> 32
    else:
        m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:reel|reels|p)/([\w-]{8,12})", u)
        if not m:
            return None
        n = 0
        for ch in m[1][:11]:
            n = n * 64 + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".index(ch)
        ts = ((n >> 23) + 1314220021721) / 1000
    if not 1_400_000_000 < ts < _t.time() + 86400:
        return None
    return datetime.fromtimestamp(ts, _tz(timedelta(hours=9))).strftime("%Y-%m-%d")


def drop_ads(items):
    """광고 추정 영상(맥이 올리는 data/market/ad_ids.json · 사용자 지시 12/16)을 나눔 → (남는 줄, 뺀 줄). 목록이 없으면 그대로."""
    try:
        bad = set(json.loads((OUT / "ad_ids.json").read_text()))
    except (OSError, ValueError):
        return items, []
    keep, ads = [], []
    for x in items:
        m = (re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", str(x.get("url") or "")) if "youtu" in str(x.get("url") or "")
             else re.search(r"/(?:video|photo|p|reel|reels)/([\w-]+)", str(x.get("url") or "")))
        u = str(x.get("url") or "")
        p = "youtube" if "youtu" in u else "tiktok" if "tiktok" in u else "instagram" if "instagram" in u else ""
        (ads if m and f"{p}:{m.group(1)}" in bad and not x.get("own") else keep).append(x)
    return keep, ads


def merge_month(platform, month, today, batches, read_at=None):
    p = OUT / f"month_{platform}_{month}.json"
    try:
        old = json.loads(p.read_text())
    except (OSError, ValueError):
        old = {}
    vids = old.get("videos") or {}
    for source, period, items in batches:
        for x in items:
            k = x["id"]
            if not k:
                continue
            if not x.get("posted"):
                x["posted"] = id_posted(x.get("url"))
            # 이번 달에 올라온 것만(올린 날을 모르면 넣고 나중에 화면에서 거름)
            if x.get("posted") and not x["posted"].startswith(month):
                continue
            v = vids.setdefault(k, {"id": k, "url": x["url"], "account": x["account"], "title": x["title"],
                                    "views": None, "likes": None, "posted": x.get("posted"), "sources": [],
                                    "first_seen": today, "last_seen": today, "own": False, "field": False})
            for f in ("views", "likes"):
                if x.get(f) is not None:
                    v[f] = max(v[f] or 0, x[f])
                    if f == "views" and read_at:
                        v["read_at"] = v["views_at"] = read_at  # 12/15 views_at = 조회수를 읽은 시각(화면 묵은 숫자 표시용) · 12/14 시간당: 이 값을 읽은 시각(분까지) — 다음 날 값과 차이로 계산
            v["posted"] = v.get("posted") or x.get("posted") or id_posted(v.get("url"))
            v["title"] = v.get("title") or x["title"]
            v["account"] = v.get("account") or x["account"]
            tag = f"{source}:{period}"
            if tag not in v["sources"]:
                v["sources"].append(tag)
            v["last_seen"] = today
            v["own"] = bool(v.get("own") or x.get("own"))
            v["field"] = bool(v.get("field") or x.get("field"))
    data = {"platform": platform, "month": month, "updated": today,
            **({"ad_items": old["ad_items"]} if old.get("ad_items") else {}),
            "videos": dict(sorted(vids.items(), key=lambda kv: -(kv[1].get("views") or 0)))}
    save(p, data)
    return data


def main():
    now = datetime.now(KST)
    today, month = now.date().isoformat(), now.strftime("%Y-%m")
    ok, fail = 0, []
    per = {p: [] for p in PLATFORMS}
    jobs = [("vosscore", p, per_) for p in PLATFORMS for per_ in VOSS_PERIODS] + [("buzzlytics", p, "weekly") for p in PLATFORMS]
    for n, (source, platform, period) in enumerate(jobs):
        if n:
            time.sleep(PAUSE)
        try:
            items = vosscore(platform, period) if source == "vosscore" else buzzlytics(platform)
        except Exception as e:  # noqa: BLE001  한 곳이 막혀도 나머지 계속 · 지난 자료 그대로
            fail.append(f"{source}/{platform}/{period}: {type(e).__name__}")
            continue
        if not items:
            fail.append(f"{source}/{platform}/{period}: 목록 없음(사이트가 바뀌었을 수 있음)")
            continue
        counts = None
        if (source, platform, period) == ("vosscore", "tiktok", "daily"):
            items, counts = topup(items)
            print(f"vosscore tiktok daily 줄 수: {counts}")
        items, ads = drop_ads(items)
        for it in items:  # 12/15 줄마다 조회수를 읽은 시각(views_at · ISO)
            it["views_at"] = now.isoformat(timespec="seconds")
        save(OUT / f"{source}_{platform}_{period}_{today}.json",
             {"source": source, "platform": platform, "period": period, "fetched_at": now.isoformat(timespec="seconds"),
              **({"counts": counts} if counts else {}), "items": items, **({"ad_items": ads} if ads else {})})
        per[platform].append((source, period, items))
        ok += 1
    for platform, batches in per.items():
        if batches:
            d = merge_month(platform, month, today, batches, now.isoformat(timespec="minutes"))
            top = list(d["videos"].values())[:3]
            print(f"{platform}: 이번 달 {len(d['videos'])}개(우리 분야 {sum(v.get('field', False) for v in d['videos'].values())}) · 상위 " +
                  " / ".join(f"@{v['account']} {v['views'] or '?'}" for v in top))
    print(f"바깥 순위: 성공 {ok}/{len(jobs)}" + (f" · 실패 {'; '.join(fail)}" if fail else ""))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
