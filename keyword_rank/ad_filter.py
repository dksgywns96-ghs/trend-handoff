#!/usr/bin/env python3
"""광고 추정 영상을 키워드 세션이 만드는 목록에서 뺀다 (사용자 지시 2026-12-16 · 총괄 일감)

- 기준 코드는 하나: youtube_monthly/server.py 의 ad_suspect(). 여기서는 들어가는 값만 맞춘다.
  · YouTube 좋아요 0 = 숨김(vosscore 는 숨김을 0 으로 줌 · 12/16 API 로 29개 확인) → None
  · Instagram 좋아요 3 이하 = 숨김 → None
- 원자료는 지우지 않음: 뺀 줄은 같은 파일의 `ad_items` 로 옮김. 우리 팀 · 손으로 넣은 영상은 빼지 않음.
- 한번 걸린 영상은 history/ad_suspects.json 에 남고, data/market/ad_ids.json 으로 올림(GitHub 수집이 읽음).
CLI: --dry(세기만)
"""
import argparse
import glob
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import china_explain as cx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
DB = ROOT / "account_tracker" / "data" / "tracker.db"
STATE = HERE / "history" / "ad_suspects.json"
IDS = "data/market/ad_ids.json"
sys.path.append(str(ROOT / "youtube_monthly"))
from server import ad_suspect  # noqa: E402

PREFIXES = ["month_youtube_", "month_tiktok_", "month_instagram_", "today_youtube_", "brief_2",
            "vosscore_youtube_daily_", "vosscore_youtube_weekly_", "vosscore_youtube_monthly_",
            "vosscore_tiktok_daily_", "vosscore_tiktok_weekly_", "vosscore_tiktok_monthly_",
            "vosscore_instagram_daily_", "vosscore_instagram_weekly_", "vosscore_instagram_monthly_",
            "buzzlytics_youtube_weekly_", "buzzlytics_tiktok_weekly_", "buzzlytics_instagram_weekly_",
            "chartslist_youtube_shorts_br_", "chartslist_youtube_shorts_gb_", "chartslist_youtube_shorts_global_",
            "chartslist_youtube_shorts_jp_", "chartslist_youtube_shorts_kr_", "chartslist_youtube_shorts_us_",
            "spytrend_", "ip_summary.json", "meme_rising.json"]
_PAT = (("youtube", re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([\w-]{11})")),
        ("tiktok", re.compile(r"tiktok\.com/.*/(?:video|photo)/(\d+)")),
        ("instagram", re.compile(r"instagram\.com/(?:[^/]+/)?(?:p|reel|reels)/([\w-]+)")))


def ref(url):
    """주소 → 'youtube:<id>' 같은 키. 영상 주소가 아니면 ''."""
    for p, rx in _PAT:
        m = rx.search(str(url or ""))
        if m:
            return f"{p}:{m.group(1)}"
    return ""


def check(platform, views, likes, comments=None, title="", channel="", cat=None, duration=None, desc="", tags=None):
    if not isinstance(views, (int, float)) or not isinstance(likes, (int, float)):
        return False
    if (platform == "youtube" and likes == 0) or (platform == "instagram" and likes <= 3):
        return False
    return bool(ad_suspect({"views": views, "likes": likes, "comments": comments, "title": title or "", "channel": channel or "",
                            "cat": cat, "duration": duration, "desc": desc or "", "tags": tags if isinstance(tags, list) else []}))


def _latest_files():
    out = []
    for p in PREFIXES:
        fs = sorted(glob.glob(str(REPO / "data/market" / (p + "*"))))
        fs = [f for f in fs if f.endswith(".json")]
        if p.startswith("month_"):
            out += fs
        elif fs:
            out.append(fs[-1])
    return out


def _rows(o):
    if isinstance(o, dict):
        yield o
        for k, x in o.items():
            if k != "ad_items":
                yield from _rows(x)
    elif isinstance(o, list):
        for x in o:
            yield from _rows(x)


def _kept_by_hand():
    keep = set()
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    for p, v in c.execute("select platform, video_id from video_seed where src='manual' or own=1"):
        keep.add(f"{p}:{v}")
    for p, v in c.execute("select platform, video_id from at_videos where own=1"):
        keep.add(f"{p}:{v}")
    c.close()
    return keep


def suspects():
    try:
        found = set(json.loads(STATE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        found = set()
    keep = _kept_by_hand()
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    for p, v, url, ch, t, vi, li, cm, cat, du in c.execute(
            "select platform,video_id,url,channel,title,views,likes,comments,category,duration_s from at_videos where views>=1000000 and coalesce(own,0)=0"):
        if "ghs" not in str(ch or "").lower() and check(p, vi, li, cm, t, ch, cat, du):
            found.add(ref(url) or f"{p}:{v}")
    c.close()
    for f in _latest_files():
        try:
            d = json.load(open(f, encoding="utf-8"))
        except ValueError:
            continue
        for r in _rows(d):
            k = ref(r.get("url"))
            if not k or r.get("own") is True or r.get("team") is True:
                continue
            if "ghs" in str(r.get("account") or r.get("channel") or "").lower():
                continue
            if r.get("ad_suspect") is True or check(k.split(":")[0], r.get("views"), r.get("likes"), r.get("comments"),
                                                   r.get("title"), r.get("account") or r.get("channel"), r.get("cat"), r.get("duration")):
                found.add(k)
    return found - keep


def known():
    """다른 작업(설명 대기열 · 밈 · 브리프)이 쓰는 목록. 파일만 읽음."""
    try:
        return set(json.loads(STATE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def is_ad(url, bad=None):
    k = ref(url)
    return bool(k) and k in (known() if bad is None else bad)


def strip(obj, bad, removed):
    """목록 · videos 사전에서 걸린 줄을 빼고 removed 에 담는다."""
    def hit(x):
        return isinstance(x, dict) and is_ad(x.get("url"), bad)
    if isinstance(obj, list):
        out = []
        for x in obj:
            if hit(x):
                removed.append(x)
            else:
                out.append(strip(x, bad, removed))
        obj[:] = out
    elif isinstance(obj, dict):
        for k, x in obj.items():
            if k == "ad_items":
                continue
            if k == "videos" and isinstance(x, dict):
                for i in [i for i, v in x.items() if hit(v)]:
                    removed.append(x.pop(i))
            else:
                strip(x, bad, removed)
    return obj


def run(dry=False):
    lock = None
    if not dry:
        lock = cx.lock_wait(1800)
        if not lock:
            print("광고 거르기: 잠금을 못 잡아 다음 회차에")
            return 0
        cx.git(REPO, "pull", "--rebase", "--autostash")
    try:
        bad = suspects()
        changed, total = [], 0
        for f in _latest_files():
            raw = open(f, encoding="utf-8").read()
            d = json.loads(raw)
            removed = []
            strip(d, bad, removed)
            if not removed:
                continue
            total += len(removed)
            print(f"{Path(f).name}: {len(removed)}개")
            if dry:
                for x in removed[:4]:
                    print("   ", x.get("views"), x.get("likes"), str(x.get("title") or "")[:70], "·", x.get("account") or x.get("channel") or "")
                continue
            if isinstance(d, dict):
                old = d.get("ad_items") or []
                have = {ref(x.get("url")) for x in old}
                d["ad_items"] = old + [x for x in removed if ref(x.get("url")) not in have]
            Path(f).write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            changed.append(str(Path(f).relative_to(REPO)))
        if dry:
            print(f"광고 추정 영상 {len(bad)}개 기억 · 지금 목록에서 뺄 줄 {total}")
            return total
        STATE.write_text(json.dumps(sorted(bad), ensure_ascii=False, indent=0), encoding="utf-8")
        text = json.dumps(sorted(bad), ensure_ascii=False, indent=0) + "\n"
        p = REPO / IDS
        if not p.exists() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")
            changed.append(IDS)
        if changed:
            cx.git(REPO, "add", *changed)
            r = cx.git(REPO, "commit", "-m", f"market: 광고 추정 영상 목록에서 뺌 {total}줄({datetime.now():%m-%d %H:%M})", "--", *changed)
            if r.returncode == 0:
                cx.git(REPO, "pull", "--rebase", "--autostash")
                r = cx.git(REPO, "push")
            print(f"push rc {r.returncode}")
        return total
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    run(ap.parse_args().dry)
