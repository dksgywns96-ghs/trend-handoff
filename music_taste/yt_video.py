#!/usr/bin/env python3
"""추천 곡마다 YouTube 영상 1개(공식 뮤직비디오 → 가사·오디오 영상 → Topic 영상 순)와 그 조회수를 찾아
out/recs.json 의 vids 맨 앞에 넣어요. (12/15 사용자 요청 · 총괄 지시)

- 길: yt-dlp 의 ytsearch(flat · 영상 정보 안 받음) · YouTube API 안 씀 · 비용 0.
- **모든 유튜브 요청은 `ops_check/yt_gate.py` 문지기를 거쳐요**(12/22 총괄 규칙): 한 번에 하나 · 요청 사이 6~12초 · 예산 10분 20번/1시간 120번 ·
  봇 확인/429 가 나오면 문지기가 쉬는 동안 새 요청을 안 보내고 이 프로그램도 그 자리에서 멈춰요(캐시는 저장 · 다음에 이어서).
  한 번 실행에 검색은 최대 MAX_SEARCH 곡까지(나머지는 다음 회차). 쿠키 · 접속 방식 바꾸기 같은 우회는 안 해요.
- 키워드가 이미 찾은 영상(공용 캐시)과 아는 영상 주소로 올린 날만 읽는 길은 검색이 아니라서 먼저 써요. 영상은 받지 않아요.
- 이어하기: cache/yt_video.json (곡 id → 결과). 이미 한 곡은 건너뜀 · '못 찾음'은 7일 뒤 다시 · 곡마다 저장.
- recs.json 은 곡마다가 아니라 끝에(그리고 20곡마다) 한꺼번에 바꿔 씀(atomic). recommend.py 가 정기 실행 끝에 이 캐시를 다시 적용해요.
"""
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ops_check"))
import yt_gate  # noqa: E402  유튜브 요청 문지기(총괄 12/21)
RECS = HERE / "out" / "recs.json"
CACHE = HERE / "cache" / "yt_video.json"
LOCK = HERE.parent / "market_ext" / ".ytsearch.lock"  # 키워드 · 음악이 yt-dlp 검색을 한 번에 하나만(12/15 총괄 규칙 · 2시간 넘은 잠금은 무시)
LOG = HERE / "logs" / "yt_video.log"
YTDLP = "/opt/homebrew/bin/yt-dlp"
RETRY_NONE_DAYS = 7
MAX_SEARCH = 40   # 한 번 실행에서 검색할 곡 수(곡당 최대 2번 요청 · 문지기 예산 안)
GATE_WHO = "음악 팀"


class GateStop(Exception):
    """문지기가 쉬는 중이거나 이번 요청이 봇 확인에 걸림 → 여기서 멈춤(다음에 이어서)."""
MAX_VIDS = 3

BAD = re.compile(r"\b(cover|covered|remix|live|slowed|sped ?up|speed ?up|reaction|karaoke|instrumental|nightcore|8d|tutorial|"
                 r"lesson|piano version|acoustic|reverb|mashup|edit audio|reupload|full album|playlist|1 hour|10 hours)\b|"
                 r"커버|리믹스|라이브|반응|리액션|가라오케|노래방|歌ってみた|弾いてみた|cover\)", re.I)
MV = re.compile(r"official\s*(music\s*)?(video|mv|m/v)|\bm/?v\b|music video|뮤직비디오|official video|公式.*(mv|ミュージックビデオ)|ミュージックビデオ", re.I)
LYR = re.compile(r"lyric|lyrics|가사|歌詞|visuali[sz]er|official audio|audio|\(audio\)|\[audio\]", re.I)
VERSION_WORDS = re.compile(r"slowed|sped|speed|remix|live|cover|instrumental|acoustic|nightcore|reverb", re.I)


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    line = f"{datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def jload(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return d


def jsave(p, obj):
    p = Path(p)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[^\w぀-ヿ㐀-鿿가-힯]+", "", s)


def strip_brackets(s):
    return re.sub(r"[\(\[\{（【].*?[\)\]\}）】]", " ", s or "").strip()


def first_artist(a):
    return re.split(r"\s*(?:&|,|;| feat\.?| ft\.?| x | with | and |、|/)\s*", a or "", maxsplit=1, flags=re.I)[0].strip()


def length_s(info):
    for f in (info or {}).get("facts") or []:
        if f.get("label") == "길이":
            m = re.match(r"(\d+):(\d+)", str(f.get("value") or ""))
            if m:
                return int(m[1]) * 60 + int(m[2])
    return None


def pick(item, cands):
    """후보 영상 중 가장 알맞은 것 하나(없으면 None). 반환: (영상 dict, 종류, 점수)"""
    title = item.get("title") or ""
    t_n = norm(strip_brackets(title)) or norm(title)
    a1 = first_artist(item.get("artist") or "")
    a_n = norm(a1)
    ver_ok = bool(VERSION_WORDS.search(title))  # 곡 자체가 slowed·remix 판이면 그 말이 들어간 영상도 허용
    want = length_s(item.get("info"))
    best = None
    for c in cands:
        ct, ch = c.get("title") or "", c.get("channel") or c.get("uploader") or ""
        if c.get("live_status") in ("is_live", "is_upcoming") or not c.get("id"):
            continue
        ct_n, ch_n = norm(ct), norm(ch)
        if not t_n or t_n not in ct_n:
            continue
        topic = bool(re.search(r"-\s*topic$", ch, re.I))
        art = bool(a_n and (a_n in ct_n or a_n in ch_n or (topic and a_n in norm(re.sub(r"-\s*topic$", "", ch, flags=re.I)))))
        official_ch = bool(c.get("channel_is_verified")) or topic or "vevo" in ch_n or (a_n and a_n in ch_n)
        dur = c.get("duration") or 0
        dur_ok = bool(want and dur and abs(dur - want) / want <= 0.15)
        if not art and not (dur_ok and official_ch):  # 가수 이름이 안 보이면 길이가 맞고 공식 채널일 때만
            continue
        if not ver_ok and BAD.search(ct):
            continue
        if want and dur and abs(dur - want) / want > 0.35 and not ver_ok:
            continue
        if MV.search(ct) and not LYR.search(ct):
            kind, base = "mv", 100
        elif LYR.search(ct):
            kind, base = "lyric", 70
        elif topic:
            kind, base = "topic", 50
        else:
            kind, base = "other", 30
        sc = base + (15 if dur_ok else 0) + (10 if official_ch else 0) + (8 if art else 0)
        sc += 2 * math.log10(max(c.get("view_count") or 1, 1))
        if best is None or sc > best[2]:
            best = (c, kind, sc)
    return best if best and best[2] >= 45 else None


def search(q):
    """yt-dlp ytsearch5 → 후보 목록. 실패하면 None."""
    try:
        r = yt_gate.run([YTDLP, "--flat-playlist", "--dump-json", "--no-warnings", "--skip-download",
                         "--socket-timeout", "20", f"ytsearch5:{q}"],
                        url="https://www.youtube.com/results?search_query=" + q.replace(" ", "+"),
                        who=GATE_WHO, kind="info", timeout=90, max_wait=600)
    except (yt_gate.Cooldown, yt_gate.Busy) as e:
        raise GateStop(str(e)) from e
    except Exception:  # noqa: BLE001
        return None
    if r.gate_blocked:
        raise GateStop("유튜브가 접속을 의심해 문지기가 쉬기 시작했어요")
    out = []
    for ln in r.stdout.splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            pass
    if r.returncode and not out:
        return None
    return out


def get_published(vid):
    """영상 하나의 올린 날(YYYY-MM-DD) · yt-dlp 정보만(영상 안 받음). 실패하면 None."""
    try:
        r = yt_gate.run([YTDLP, "--skip-download", "--no-warnings", "--socket-timeout", "20",
                         "--print", "%(upload_date)s", f"https://www.youtube.com/watch?v={vid}"],
                        url=f"https://www.youtube.com/watch?v={vid}", who=GATE_WHO, kind="info", timeout=60, max_wait=600)
    except (yt_gate.Cooldown, yt_gate.Busy) as e:
        raise GateStop(str(e)) from e
    except Exception:  # noqa: BLE001
        return None
    if r.gate_blocked:
        raise GateStop("유튜브가 접속을 의심해 문지기가 쉬기 시작했어요")
    d = (r.stdout or "").strip().splitlines()[-1:] or [""]
    return f"{d[0][:4]}-{d[0][4:6]}-{d[0][6:8]}" if re.fullmatch(r"\d{8}", d[0]) else None


def fill_published(cache):
    """cache 에서 올린 날이 없는 영상만 읽어 채움(곡마다 저장 · 5~8초 간격 · 10개마다 30초 · 연달아 3번 실패하면 멈춤)."""
    todo = [k for k, v in cache.items() if v.get("video_id") and not v.get("published")]
    log(f"올린 날 읽기: {len(todo)}곡")
    fails = got = 0
    for i, k in enumerate(todo):
        try:
            LOCK.touch()
        except OSError:
            pass
        try:
            d = get_published(cache[k]["video_id"])
        except GateStop as e:
            log(f"올린 날 읽기 멈춤: {e}")
            break
        if d:
            cache[k]["published"] = d
            got += 1
            fails = 0
            jsave(CACHE, cache)
        else:
            fails += 1
            if fails >= 3:
                log("올린 날 읽기 연달아 3번 실패 → 여기서 멈춰요(나중에 이어서)")
                break
    log(f"올린 날 {got}곡 채움")


def entry(c, kind):
    vid = c["id"]
    return {"platform": "youtube", "kind": kind, "official": kind in ("mv", "lyric", "topic"),
            "title": c.get("title"), "url": f"https://www.youtube.com/watch?v={vid}", "video_id": vid,
            "views": c.get("view_count"), "account": c.get("channel") or c.get("uploader"),
            "duration_s": c.get("duration"), "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "primary": True}


def keyword_cands():
    """키워드가 이미 모은 차트 곡의 YouTube 영상(music_charts.json vids) → 곡 id → 후보 목록(읽기만 · 검색 0)."""
    out = {}
    try:
        mc = jload(HERE.parent / "data" / "market" / "music_charts.json", {})
        for ch in mc.get("charts") or []:
            for row in ch.get("rows") or []:
                for v in row.get("vids") or []:
                    m = re.search(r"[?&]v=([\w-]{11})", v.get("url") or "")
                    if row.get("id") and v.get("platform") == "youtube" and m:
                        out.setdefault(row["id"], []).append({"id": m[1], "title": v.get("title"), "channel": v.get("account"),
                                                             "view_count": v.get("views"), "duration": None})
    except Exception:  # noqa: BLE001
        pass
    return out


def apply_one(item, cache):
    """캐시에 영상이 있으면 item['vids'] 맨 앞에 넣어요(이미 있으면 바꿔 넣음 · 다른 영상 최대 MAX_VIDS)."""
    hit = cache.get(item.get("id"))
    olds = [v for v in item.get("vids") or [] if not (v.get("platform") == "youtube" and v.get("primary"))]
    if hit and hit.get("video_id"):
        e = {k: hit.get(k) for k in ("platform", "kind", "official", "title", "url", "video_id", "views", "account",
                                     "duration_s", "thumb", "primary", "published")}
        item["vids"] = ([e] + olds)[:MAX_VIDS]
        return True
    item["vids"] = olds
    return False


def apply_all(recs, cache):
    n = 0
    for it in (recs.get("items") or []) + (recs.get("missed_top") or []):
        if isinstance(it, dict) and it.get("id"):
            n += apply_one(it, cache)
    return n


def targets(recs):
    seen, out = set(), []
    for it in (recs.get("items") or []) + (recs.get("missed_top") or []):
        if isinstance(it, dict) and it.get("id") and it["id"] not in seen and it.get("title"):
            seen.add(it["id"])
            out.append(it)
    return out


def get_lock():
    """있으면 끝날 때까지 기다림(2시간 넘은 잠금은 무시) · 내가 만들고 끝나면 지움."""
    while LOCK.exists() and time.time() - LOCK.stat().st_mtime < 7200:
        log("다른 세션이 yt-dlp 검색 중(.ytsearch.lock) · 1분 기다려요")
        time.sleep(60)
    LOCK.parent.mkdir(exist_ok=True)
    LOCK.write_text(f"music_taste yt_video pid {os.getpid()} {datetime.now():%m-%d %H:%M}\n", encoding="utf-8")


def release_lock():
    try:
        if LOCK.exists() and f"pid {os.getpid()} " in LOCK.read_text(encoding="utf-8"):
            LOCK.unlink()
    except OSError:
        pass


def main():
    if "--apply-only" not in sys.argv:
        get_lock()
    try:
        _main()
    finally:
        release_lock()


def _main():
    if "--apply-only" in sys.argv:
        recs, cache = jload(RECS, {}), jload(CACHE, {})
        print("적용", apply_all(recs, cache))
        jsave(RECS, recs)
        return
    recs, cache = jload(RECS, {}), jload(CACHE, {})
    # missed_top 은 info 칸이 없을 수 있어 같은 id 의 items 줄에서 길이를 빌려요
    info_by = {i["id"]: i.get("info") for i in recs.get("items") or [] if i.get("id")}
    todo = []
    for it in targets(recs):
        h = cache.get(it["id"])
        if h and (h.get("video_id") or (h.get("tried") or "") > str(date.today() - timedelta(days=RETRY_NONE_DAYS))):
            continue
        todo.append(it)
    limit = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--limit=")), 0)
    if limit:
        todo = todo[:limit]
    log(f"영상 찾기 시작: 할 곡 {len(todo)} · 이미 {sum(1 for h in cache.values() if h.get('video_id'))}곡 있음")
    fails = done = shared = searched = 0
    kc = keyword_cands()
    for i, it in enumerate(todo):
        got0 = pick({**it, "info": it.get("info") or info_by.get(it["id"])}, kc.get(it["id"]) or [])
        if got0:  # 키워드가 이미 찾은 영상이 제목 · 가수 맞으면 그대로 씀(검색 안 함 · 12/15 총괄)
            c, kind, sc = got0
            cache[it["id"]] = {**entry(c, kind), "score": round(sc, 1), "tried": str(date.today()), "from": "keyword"}
            jsave(CACHE, cache)
            shared += 1
            continue
        if searched >= MAX_SEARCH:
            log(f"이번엔 검색 {MAX_SEARCH}곡까지만 했어요 · 남은 곡은 다음 회차에")
            break
        try:
            LOCK.touch()
        except OSError:
            pass
        item = dict(it)
        item["info"] = it.get("info") or info_by.get(it["id"])
        cands, tried_q, gate_stop = None, 0, False
        searched += 1
        for q in (f"{first_artist(it.get('artist'))} {strip_brackets(it['title'])}".strip(),
                  f"{first_artist(it.get('artist'))} {strip_brackets(it['title'])} official".strip()):
            try:
                res = search(q)
            except GateStop as e:
                log(f"검색 멈춤: {e}")
                gate_stop = True
                res = None
                break
            tried_q += 1
            if res is None:
                fails += 1
                cands = None
                break
            fails = 0
            cands = res
            got = pick(item, res)
            if got:
                break
        if gate_stop:
            break
        if cands is None:  # 검색 자체가 실패
            if fails >= 3:
                log("연달아 3번 실패 → 여기서 멈춰요(캐시는 저장됨 · 나중에 다시 돌리면 이어서)")
                break
            continue
        got = pick(item, cands)
        if got:
            c, kind, sc = got
            cache[it["id"]] = {**entry(c, kind), "score": round(sc, 1), "tried": str(date.today())}
            log(f"✓ {it['title'][:28]} · {kind} · {c.get('view_count')} · {c.get('channel')}")
        else:
            cache[it["id"]] = {"video_id": None, "tried": str(date.today()), "n": len(cands)}
            log(f"✗ 못 찾음 {it['title'][:28]} (후보 {len(cands)})")
        done += 1
        jsave(CACHE, cache)
        if done % 20 == 0:
            r2 = jload(RECS, recs)
            apply_all(r2, cache)
            jsave(RECS, r2)
    fill_published(cache)
    recs = jload(RECS, recs)
    n = apply_all(recs, cache)
    jsave(RECS, recs)
    tot = len(targets(recs))
    log(f"끝: (키워드 영상 그대로 쓴 {shared}곡) 영상 {n}/{tot} · 조회수 {sum(1 for i in (recs.get('items') or []) if any(v.get('platform')=='youtube' and v.get('views') for v in i.get('vids') or []))} (추천 150 중)")


if __name__ == "__main__":
    main()
