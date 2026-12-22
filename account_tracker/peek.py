"""🏠 채널 학습 칸 '이름 바로 확인'(GET /api/learn_peek · 2026-12-08 · 총괄 · 사용자 지시)

주소 → {ok, platform, url, name, handle, thumb, followers, from, note}
- 먼저 우리 DB(이미 추적 · 학습한 채널)에서 찾고, 없을 때만 밖에 물어요.
- YouTube = channels.list(forHandle · id · 1단위 · 하루 PEEK_DAILY 번까지 · search.list 안 씀)
- TikTok = yt-dlp 공개 프로필(영상 1개 목록 · 쿠키 없음 · 한 번에 하나)
- Instagram = business_discovery(공식 · 무료) · 개인 계정이면 이름 없이 '열어 확인'
- 빌리빌리 · 도우인 = 우리 자료(cn_channels)에 있으면 그 이름 · 없으면 '열어 확인'(API 안 씀)
- 결과는 6시간 맡아 둬요(같은 주소를 여러 번 물어도 한 번만).
"""
import json
import re
import subprocess
import threading
import time

import sources

PEEK_DAILY = 50          # YouTube channels.list 하루 상한(1단위씩)
FRESH_PER_MIN = 20       # 밖에 묻는 확인(맡아 둔 것 빼고) 1분 상한 · 전체
IG_PER_HOUR = 10         # Instagram 은 시간당 약 80회 Meta 한도를 수집과 나눠 써서 따로 상한(보안 점검 12/8)
TTL = 6 * 3600
CACHE_MAX = 500
_CACHE, _RECENT, _IG = {}, [], []
_LOCK = threading.Lock()
_TT = threading.Semaphore(1)
_HTTPS = ("https://",)


def _https(u):
    return u if isinstance(u, str) and u.startswith(_HTTPS) and len(u) < 1000 else None


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _from_db(conn, kind, val, url):
    try:
        if kind == "youtube":
            k, v = val
            r = conn.execute("SELECT channel_id, title, handle, thumb FROM channels WHERE " + ("channel_id=?" if k == "id" else "lower(handle)=lower(?)"), (v,)).fetchone()
            if r:
                s = conn.execute("SELECT subs FROM channel_daily WHERE channel_id=? ORDER BY date DESC LIMIT 1", (r[0],)).fetchone()
                return {"name": r[1], "handle": r[2], "thumb": _https(r[3]), "followers": s[0] if s else None, "_cid": r[0]}
        elif kind == "tiktok":
            r = conn.execute("SELECT title, thumb FROM tt_accounts WHERE lower(handle)=lower(?)", (val,)).fetchone()
            if r and r[0]:
                return {"name": r[0], "handle": val, "thumb": _https(r[1]), "followers": None}
        elif kind == "instagram":
            r = conn.execute("SELECT title, thumb, handle FROM ig_accounts WHERE handle=?", (val.lower(),)).fetchone()
            if r and r[0]:
                f = conn.execute("SELECT followers FROM ig_account_daily WHERE handle=? ORDER BY date DESC LIMIT 1", (r[2],)).fetchone()
                return {"name": r[0], "handle": "@" + r[2], "thumb": _https(r[1]), "followers": f[0] if f else None}
        else:
            r = conn.execute("SELECT name, followers, avatar FROM cn_channels WHERE url=?", (url,)).fetchone()
            if r and r[0]:
                return {"name": r[0], "handle": None, "thumb": _https(r[2]), "followers": r[1]}
    except Exception:  # 표가 아직 없으면 밖에서 찾기로
        return None
    return None


def _youtube(conn, val):
    from yt import YT
    from collect import fetch_channel
    yt = YT(conn, bucket="peek")
    if yt.used("peek:channels")[0] >= PEEK_DAILY:
        return None, f"오늘 YouTube 이름 확인을 {PEEK_DAILY}번 다 썼어요(내일 다시 · 채널을 열어 확인해 주세요)."
    it = fetch_channel(yt, *val)
    if not it:
        return None, "YouTube 에서 이 채널을 찾지 못했어요. 주소를 다시 확인해 주세요."
    sn, st = it.get("snippet") or {}, it.get("statistics") or {}
    th = (sn.get("thumbnails") or {}).get("default") or {}
    return {"name": sn.get("title"), "handle": sn.get("customUrl"), "thumb": _https(th.get("url")),
            "followers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")), "_cid": it.get("id")}, None


def _tiktok(val):
    import tiktok
    if not _TT.acquire(timeout=30):
        return None, "다른 TikTok 확인이 끝나지 않았어요. 잠시 뒤 다시 해 주세요."
    try:
        cmd = [tiktok.YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--flat-playlist",
               "--playlist-end", "1", "-J", "--no-warnings", "--", f"https://www.tiktok.com/{val}"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    finally:
        _TT.release()
    if r.returncode != 0:
        return None, "TikTok 공개 프로필을 읽지 못했어요(비공개 · 없는 계정이거나 잠깐 막힘). 열어서 확인해 주세요."
    try:
        d = json.loads(r.stdout or "{}")
    except ValueError:
        return None, "TikTok 결과를 읽지 못했어요."
    ents = [e for e in (d.get("entries") or []) if isinstance(e, dict)]
    name = next((e.get("channel") for e in ents if e.get("channel")), None) or d.get("uploader") or None
    return {"name": name, "handle": val, "thumb": None, "followers": _int(d.get("channel_follower_count"))}, None


def _instagram(val):
    import instagram
    with _LOCK:
        now = time.time()
        _IG[:] = [t for t in _IG if now - t < 3600]
        if len(_IG) >= IG_PER_HOUR:
            return None, f"Instagram 이름 확인은 한 시간에 {IG_PER_HOUR}번까지예요(수집과 한도를 나눠 써요). 열어서 확인해 주세요."
        _IG.append(now)
    try:
        b, _ = instagram.fetch(val)
    except instagram.NotPro:
        return None, "개인 계정이거나 없는 이름이라 미리 볼 수 없어요(열어서 확인해 주세요 · 개인 계정은 넣으면 비서가 공개 화면으로 읽어요)."
    except Exception as e:
        return None, "Instagram 확인 실패: " + instagram.scrub(e)[:120]
    return {"name": b.get("name") or b.get("username"), "handle": "@" + (b.get("username") or val),
            "thumb": _https(b.get("profile_picture_url")), "followers": _int(b.get("followers_count"))}, None


_LEARN_ORDER = {"done": 0, "running": 1, "queued": 2, "trial": 3}


def _learn_state(conn, url, cid):
    """12/21 총괄 · 대시보드 부탁: 이 채널을 이미 학습했나(learn_log 전체 기준 · 캐시 안 함 · API 0)
    → {learned, state, via, learned_at} · state = done|running|queued|trial|trial_out|auto_out|error … 없으면 None"""
    none = {"learned": False, "state": None, "via": None, "learned_at": None}
    p = sources.platform(url)
    if not p:
        return none
    kind, val = p
    keys = set()
    if kind == "youtube":
        k, v = val
        if cid:
            keys.add(str(cid).lower())
        if k == "id":
            keys.add(v.lower())
        else:
            keys.add(v.lstrip("@").lower())
            try:
                r = conn.execute("SELECT channel_id FROM channels WHERE lower(handle)=lower(?)", (v,)).fetchone()
                if r and r[0]:
                    keys.add(r[0].lower())
            except Exception:  # noqa: BLE001
                pass
    elif kind in ("tiktok", "instagram"):
        keys.add(str(val).lstrip("@").lower())
    else:
        keys.add(url.lower())
    keys.discard("")
    try:
        q = "SELECT state, via, done_at, at FROM learn_log WHERE platform=? AND (lower(url)=lower(?)"
        args = [kind, url]
        if keys:
            q += " OR key IN (%s)" % ",".join("?" * len(keys))
            args += sorted(keys)
        rows = conn.execute(q + ") ORDER BY id DESC", args).fetchall()
    except Exception:  # noqa: BLE001
        return none
    if not rows:
        return none
    st, via, done_at, at = sorted(rows, key=lambda r: _LEARN_ORDER.get(r[0], 9))[0]
    return {"learned": st == "done", "state": st, "via": via or None, "learned_at": ((done_at or at) or "")[:10] or None}


def peek(conn, entry):
    """반환 (자료, http 코드) — 확인 결과(캐시 가능) + 이미 학습했나(매번 새로 · 12/21)"""
    d, code = _peek(conn, entry)
    d = dict(d)
    cid = d.pop("_cid", None)
    if d.get("ok") and isinstance(d.get("url"), str):
        d.update(_learn_state(conn, d["url"], cid))
    return d, code


def _peek(conn, entry):
    """반환 (자료, http 코드)"""
    if not sources.platform(entry) and sources.needs_lookup(entry):  # /c/ · /user/ · 옛 맞춤 주소 · vt.tiktok 짧은 주소(12/8) · 밖에 묻는 몫으로 셈
        with _LOCK:
            now = time.time()
            _RECENT[:] = [t for t in _RECENT if now - t < 60]
            if len(_RECENT) >= FRESH_PER_MIN:
                return {"ok": False, "error": "확인 요청이 많아요. 잠시 뒤 다시 해 주세요."}, 429
            _RECENT.append(now)
        try:
            entry = sources.resolve(entry)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
    p = sources.platform(entry)
    if not p:
        return {"ok": False, "error": "YouTube · TikTok · Instagram · 빌리빌리 · 도우인 채널 주소만 확인할 수 있어요."}, 400
    kind, val = p
    url = sources.canonical(kind, val)
    ck = (kind, json.dumps(val))
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(ck)
        if hit and now - hit[0] < TTL:
            return hit[1], 200
    base = {"ok": True, "platform": kind, "url": url, "name": None, "handle": None, "thumb": None, "followers": None, "from": None, "note": None}
    got = _from_db(conn, kind, val, url)
    if got:
        out = {**base, **got, "from": "db"}
    elif kind in ("bilibili", "douyin"):
        out = {**base, "from": "none", "note": "아직 읽지 않은 채널이에요. 열어서 확인해 주세요(넣으면 다음 비서 읽기 때 이름이 생겨요)."}
    else:
        with _LOCK:
            _RECENT[:] = [t for t in _RECENT if now - t < 60]
            if len(_RECENT) >= FRESH_PER_MIN:
                return {**base, "from": "none", "note": "확인 요청이 많아요. 잠시 뒤 다시 해 주세요(열어서 확인해도 돼요)."}, 429
            _RECENT.append(now)
        try:
            got, note = _youtube(conn, val) if kind == "youtube" else _tiktok(val) if kind == "tiktok" else _instagram(val)
        except Exception as e:  # noqa: BLE001
            got, note = None, "확인하지 못했어요(" + type(e).__name__ + "). 열어서 확인해 주세요."
        out = {**base, **(got or {}), "from": kind if got else "none", "note": note}
    for k in ("name", "handle"):  # 보이지 않는 글자(예: 이름이 \u200c 하나뿐인 채널)는 빼고 · 비면 None → 화면이 핸들로
        if isinstance(out.get(k), str):
            out[k] = (sources.clean_name(out[k]) or "")[:120] or None
    with _LOCK:
        if len(_CACHE) >= CACHE_MAX:
            for k in sorted(_CACHE, key=lambda k: _CACHE[k][0])[:CACHE_MAX // 5]:
                _CACHE.pop(k, None)
        if out.get("name") or out.get("from") == "none" and kind in ("bilibili", "douyin"):
            _CACHE[ck] = (now, out)
    return out, 200
