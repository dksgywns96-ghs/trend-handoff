#!/usr/bin/env python3
"""🎵 곡 영상(vids[0] · YouTube)의 업로드 날짜 → history/music_yt_dates.json {영상 번호: "YYYY-MM-DD"} (12/15 사용자 요청 · 비용 0 · API 0).
yt-dlp upload_date(없으면 release_timestamp) · 10개씩 한 번에 · 묶음 사이 5~8초 · 음악 팀과 같은 잠금(market_ext/.ytsearch.lock) · 08:40~09:15 안 돎 · 못 읽은 영상은 7일 뒤 다시.
music_charts.finish() 가 vids[0].published 로 넣어요."""
import json, random, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import music_yt_pick as P  # noqa: E402

DATES = HERE / "history" / "music_yt_dates.json"
YTDLP = P.YTDLP


def vid_of(u):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", u or "")
    return m.group(1) if m else None


def targets():
    d = P.jload(P.MARKET / "music_charts.json", {})
    seen, out = set(), []
    for c in d.get("charts") or []:
        for r in c.get("rows") or []:
            for v in (r.get("vids") or [])[:1]:
                i = vid_of(v.get("url"))
                if i and i not in seen and r.get("vd_src") == "youtube":
                    seen.add(i)
                    out.append(i)
    return out


def read_batch(ids):
    r = subprocess.run([YTDLP, "--skip-download", "--no-warnings", "--ignore-errors", "--print", "%(id)s|%(upload_date)s|%(release_timestamp)s"]
                       + [f"https://www.youtube.com/watch?v={i}" for i in ids], capture_output=True, text=True, timeout=300)
    got = {}
    for line in r.stdout.splitlines():
        p = line.split("|")
        if len(p) != 3:
            continue
        i, ud, rt = p
        if re.fullmatch(r"\d{8}", ud):
            got[i] = f"{ud[:4]}-{ud[4:6]}-{ud[6:]}"
        elif rt.isdigit():
            got[i] = datetime.fromtimestamp(int(rt), timezone.utc).strftime("%Y-%m-%d")
    return got


def run():
    cache = P.jload(DATES, {})
    cut = (datetime.now() - timedelta(days=7)).isoformat()
    todo = [i for i in targets() if not (i in cache and (cache[i].get("d") or cache[i].get("t", "") > cut))]
    print(f"대상 {len(todo)}개", flush=True)
    if not todo or not P.lock_wait():
        return 0
    n = made = fails = 0
    try:
        for k in range(0, len(todo), 10):
            if P.quiet_now():
                print("08:40~09:15 · 쉬어요", flush=True)
                break
            part = todo[k:k + 10]
            try:
                got = read_batch(part)
                fails = 0
            except Exception as ex:  # noqa: BLE001
                fails += 1
                print(f"실패 {type(ex).__name__}", flush=True)
                if fails >= 3:
                    time.sleep(300)
                    fails = 0
                continue
            now = datetime.now().isoformat(timespec="seconds")
            for i in part:
                cache[i] = {"d": got.get(i), "t": now}
            made += len(got)
            DATES.write_text(json.dumps(cache, ensure_ascii=False))
            print(f"{min(k + 10, len(todo))}/{len(todo)} · 날짜 {made}", flush=True)
            time.sleep(random.uniform(5, 8))
    finally:
        P.LOCK.unlink(missing_ok=True)
    return made


if __name__ == "__main__":
    print(run())
