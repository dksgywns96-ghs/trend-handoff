"""놓친 영상 자동 보강(성장형) — 2026-12-16 총괄 · 사용자 승인('놓치는 경우를 최소화할 수 있게 발전되는 성장형 시스템')

입력: ../market_ext/double_check_missed.json — 총괄 더블 체크(ops_check/double_check.py · 10:50 · 18:50)가 갱신하는 '바깥 큰 영상 중 우리가 못 잡은 것' 장부.
① 놓친 영상 채우기 → at_videos(src='double_check' · 더블 체크가 이 표시는 '미리 잡은 것'에서 뺌)
   YouTube videos.list(50개 1단위) · TikTok yt-dlp(하루 20개 · 5~9초 쉼) · Instagram 은 영상 하나씩 못 읽음(Graph) → 계정 추적으로.
② 그 영상의 계정을 추적에 자동 추가(목록 메모 '더블 체크 놓친 영상 · 자동 추가') — 플랫폼마다 하루 5곳 · 이 출처 100곳 상한
   · 목록 전체 상한(sources.LIST_MAX) · TikTok · IG 계정 상한 안에서 사람 몫 남김 · 여러 번 나온 · 조회 큰 계정 먼저
   · 뉴스 · 정치 · 성인 · 재업로드 모음 · 어린이용 · 우리 팀 · 이미 추적 · 한 번 뺀 계정은 안 넣음 · IG 는 프로 계정만.
③ 이미 추적 중인 계정이 놓쳤으면 까닭 나눠 세기(실패 · 주기 · 쪽수 · 창 밖 · 기타) · 고칠 수 있는 것(쪽수 → 전체 기간 먼저 읽기)만 고침.
④ 성장: 넣은 지 21일 동안 큰 영상(100만↑)을 우리가 먼저 잡은 적이 0 이면 자동으로 뺌(모은 기록은 남김) · 자주 내는 곳은 먼저 읽기(hot).
   플랫폼별 숫자 → ../market_ext/double_check_fill.json (총괄 점검용 · 팀 자료 없음).
⑤ 막히면 market_ext/막혔을_때.md(blockflag) · YouTube 는 이 일 하루 250단위 안(추적 몫 추정 포함) · 공용 합계 9,000 넘으면 멈춤 · search.list 0 · Apify 0.
끄기: missed_fill.off(전체) · missed_fill_<플랫폼>.off(그 플랫폼 새 추가만). 되돌리기: 목록에서 메모 '더블 체크' 줄 지우기.
"""
import json
import random
import re
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LEDGER = ROOT / "market_ext" / "double_check_missed.json"
STATS = ROOT / "market_ext" / "double_check_fill.json"
LOG = HERE / "logs" / "missed_fill.log"
OFF = HERE / "missed_fill.off"
KST = timezone(timedelta(hours=9))
PLATS = ("youtube", "tiktok", "instagram")
SRC = "double_check"
MEMO = "더블 체크 놓친 영상 · 자동 추가"
ADD_PER_DAY = 5
SRC_CAP = 100
LIST_RESERVE = 20          # 목록 전체 상한(600)에서 사람 몫으로 늘 남겨 둠
ACC_RESERVE = 10           # TikTok(200) · IG(150) 계정 상한에서 남겨 둠
YT_UNITS_DAY = 250         # 이 일로 하루 쓰는 YouTube 단위(채우기 + 넣은 채널 추적 추정)
YT_UNITS_PER_CH = 2.5      # 추적 채널 하나가 하루 쓰는 단위 추정(channels 묶음 · playlistItems · videos)
STOP_TOTAL = 9000
TT_READ_DAY = 20
IG_PRO_DAY = 5             # IG 프로 계정 확인(business_discovery 1호출) 하루 상한
DROP_DAYS = 21
BIG = 1_000_000            # '큰 영상' 기준(성장 판정 · 먼저 잡은 수)
HOT_MIN = 2                # 넣은 뒤 큰 영상을 이만큼 먼저 잡으면 '먼저 읽기'
DEEP_PER_DAY = 5           # 까닭 '쪽수' → 전체 기간 먼저 읽기로 올리는 계정 하루 상한

# 12/21 총괄 승인: YouTube · TikTok 자동 추가는 '우리 분야'만(게임 · 애니 · 스토리 쇼츠) — 취향 ★1↑ · 🎯1↑ 이거나 이 낱말이 있을 때
FIELD_RE = re.compile(
    r"roblox|로블록스|minecraft|마인크래프트|fortnite|포트나이트|brawl ?stars|free ?fire|mobile legends|genshin|honkai|zenless|valorant|pokemon|포켓몬"
    r"|poppy ?playtime|garten ?of|skibidi|sprunki|italian ?brainrot|brainrot|among ?us|fnaf|five nights|doors|gaming|gameplay|\bgamer\b|\bgame\b|게임"
    r"|anime|애니|animation|animated|animat|cartoon|만화|webtoon|웹툰|\bmanga\b|\boc\b|story ?time|storytime|스토리", re.I)


def _in_field(p, key, name, vs, sc):
    """놓친 영상 묶음이 우리 분야인가(API 0) → True/False"""
    text = " ".join([name or "", key] + [(x.get("title") or "") + " " + " ".join(x.get("tags") or []) for x in vs])
    if FIELD_RE.search(text):
        return True
    if sc is None:
        return False
    for x in vs:
        try:
            if (sc.score(p, x.get("title") or "", x.get("tags"))[1] or 0) >= 1 or (sc.like_us(p, x.get("title") or "", x.get("tags"))[1] or 0) >= 1:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


BAD_RE = re.compile(
    r"\bnews\b|뉴스|\bcnn\b|fox ?news|\babc ?\d+|\bnbc\b|\bcbs\b|\bbbc\b|reuters|politic|정치|선거|대통령|election|bodycam|breaking"  # 뉴스 · 정치
    r"|nsfw|onlyfans|\b18\+|성인|19금|야동|sexy|bikini"                                                                          # 성인
    r"|compilation|모음집|best of|re-?upload|재업|clips? daily|daily clips|highlights? daily|memes? daily|funny moments", re.I)    # 재업로드 모음


def now():
    return datetime.now(KST)


def today():
    return now().strftime("%Y-%m-%d")


def log(msg, out=print):
    line = f"{now().strftime('%Y-%m-%d %H:%M')} · {msg}"
    try:
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if out:
        out("  · 놓친 영상 보강: " + msg)


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS dc_videos (platform TEXT, id TEXT, account TEXT, state TEXT, cause TEXT, views INTEGER,
        first_seen TEXT, at TEXT, note TEXT, PRIMARY KEY(platform, id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS dc_accounts (platform TEXT, key TEXT, name TEXT, state TEXT, why TEXT, n_missed INTEGER,
        max_views INTEGER, added_at TEXT, out_at TEXT, caught INTEGER DEFAULT 0, PRIMARY KEY(platform, key))""")
    conn.execute("CREATE TABLE IF NOT EXISTS dc_log (date TEXT, platform TEXT, kind TEXT, key TEXT)")
    conn.commit()


def _day_n(conn, p, kind):
    return conn.execute("SELECT COUNT(*) FROM dc_log WHERE date=? AND platform=? AND kind=?", (today(), p, kind)).fetchone()[0]


def _mark(conn, p, kind, key):
    conn.execute("INSERT INTO dc_log VALUES (?,?,?,?)", (today(), p, kind, key))


def ledger(p=None):
    try:
        d = json.loads(LEDGER.read_text(encoding="utf-8"))
        items = d.get("items") or {}
    except (OSError, ValueError, AttributeError):
        return []
    out = [v for v in items.values() if isinstance(v, dict) and v.get("platform") in PLATS and v.get("id")]
    return [v for v in out if not p or v["platform"] == p]


def _vset(conn, p, vid, **kw):
    cols = ["account", "state", "cause", "views", "note"]
    row = conn.execute("SELECT 1 FROM dc_videos WHERE platform=? AND id=?", (p, vid)).fetchone()
    if row is None:
        conn.execute("INSERT INTO dc_videos (platform, id, first_seen, at) VALUES (?,?,?,?)", (p, vid, today(), now().isoformat(timespec="minutes")))
    sets = [(c, kw[c]) for c in cols if c in kw]
    if sets:
        conn.execute(f"UPDATE dc_videos SET {', '.join(c + '=?' for c, _ in sets)}, at=? WHERE platform=? AND id=?",
                     [v for _, v in sets] + [now().isoformat(timespec="minutes"), p, vid])


def _tracked(conn, p):
    """{key: (status, last_ok_or_try)} — 지금 추적 중(active=1)"""
    if p == "youtube":
        return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT channel_id, status, updated_at FROM channels WHERE active=1")}
    if p == "tiktok":
        return {(r[0] or "").lstrip("@").lower(): (r[1], r[2]) for r in conn.execute("SELECT handle, status, last_ok FROM tt_accounts WHERE active=1")}
    return {(r[0] or "").lower(): (r[1], r[2]) for r in conn.execute("SELECT handle, status, last_ok FROM ig_accounts WHERE active=1")}


def _ever(conn, p):
    """한 번이라도 목록 · 시험 · 이 일에서 다룬 계정(다시 자동으로 안 넣음)"""
    s = set()
    if p == "youtube":
        s |= {r[0] for r in conn.execute("SELECT channel_id FROM channels")}
    elif p == "tiktok":
        s |= {(r[0] or "").lstrip("@").lower() for r in conn.execute("SELECT handle FROM tt_accounts")}
    else:
        s |= {(r[0] or "").lower() for r in conn.execute("SELECT handle FROM ig_accounts")}
    s |= {r[0] for r in conn.execute("SELECT key FROM dc_accounts WHERE platform=?", (p,))}
    try:
        s |= {r[0] for r in conn.execute("SELECT id FROM suggest_state WHERE platform=? AND state IN ('trial_out','dismissed')", (p,))}
    except sqlite3.Error:
        pass
    try:
        import taste
        s |= {h.lstrip("@").lower() for h in (taste.OWN_TT if p == "tiktok" else taste.OWN_IG if p == "instagram" else [])}
    except Exception:
        pass
    return s


def _room(p):
    """오늘 더 넣을 수 있는 자리(목록 전체 상한 · 플랫폼 계정 상한 · 사람 몫 남김)"""
    import sources
    try:
        L = sources.read_list()
    except Exception:
        return 0
    room = sources.LIST_MAX - LIST_RESERVE - len(L)
    if p == "tiktok":
        import tiktok
        room = min(room, tiktok.TT_MAX_ACCOUNTS - ACC_RESERVE - sum(1 for x in L if x["platform"] == "tiktok"))
    elif p == "instagram":
        import instagram
        room = min(room, instagram.IG_MAX_ACCOUNTS - ACC_RESERVE - sum(1 for x in L if x["platform"] == "instagram"))
    return max(0, room)


def _add(conn, p, key, name, why, n, mx, out):
    import sources
    import suggest
    try:  # 목록 메모로 출처 표시(사람이 메모를 바꾸면 자동으로 안 뺌)
        sources.add_entry(suggest.canon_url(p, key), False, MEMO)
    except ValueError as e:
        log(f"{p} {key} 못 넣음: {e}", out)
        return False
    conn.execute("""INSERT OR REPLACE INTO dc_accounts (platform, key, name, state, why, n_missed, max_views, added_at, caught)
                    VALUES (?,?,?,?,?,?,?,?,0)""", (p, key, (name or key)[:80], "in", why[:160], n, mx, now().isoformat(timespec="seconds")))
    _mark(conn, p, "add", key)
    return True


def _skip_acc(conn, p, key, name, why, n, mx):
    conn.execute("""INSERT INTO dc_accounts (platform, key, name, state, why, n_missed, max_views, added_at) VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(platform, key) DO NOTHING""", (p, key, (name or key)[:80], "skip", why[:160], n, mx, now().isoformat(timespec="seconds")))


# ───────────────────────── ③ 이미 추적 중인데 놓친 까닭 ─────────────────────────
def _cause(conn, p, key, v, st):
    """→ (까닭, 고친 것 | None). fail 실패 · cycle 아직 안 읽은 시간 · pages 최근 창보다 옛 영상(전체 기간이 아직) · window 창 안인데 없음"""
    status, last = st
    if status not in (None, "ok", "", "novideo"):
        return "fail", None
    posted = v.get("posted") or ""
    if not posted:  # 장부에 올린 날이 없으면 채워 넣은 at_videos 의 것
        r = conn.execute("SELECT published FROM at_videos WHERE platform=? AND video_id=?", (p, v["id"])).fetchone()
        posted = (r[0] if r else "") or ""
    if p == "youtube":
        rows = conn.execute("SELECT MIN(published), MAX(published), COUNT(*) FROM videos WHERE channel_id=?", (key,)).fetchone()
    elif p == "tiktok":
        rows = conn.execute("SELECT MIN(published), MAX(published), COUNT(*) FROM tt_videos WHERE lower(ltrim(handle,'@'))=?", (key,)).fetchone()
    else:
        rows = conn.execute("SELECT MIN(published), MAX(published), COUNT(*) FROM ig_media WHERE lower(handle)=?", (key,)).fetchone()
    lo, hi, n = rows or (None, None, 0)
    if not n:
        return "fail", None
    if posted and last and posted[:10] > str(last)[:10]:
        return "cycle", None
    if posted and lo and posted < lo:
        at = conn.execute("SELECT done, prio FROM at_channels WHERE platform=? AND channel_id=?", (p, key)).fetchone()
        if at and not at[0] and at[1] > 0 and _day_n(conn, p, "deep") < DEEP_PER_DAY:
            conn.execute("UPDATE at_channels SET prio=0 WHERE platform=? AND channel_id=?", (p, key))  # 전체 기간 먼저 읽기
            _mark(conn, p, "deep", key)
            return "pages", "전체 기간 먼저 읽기로 올림"
        return "pages", None
    if not posted:
        return "unknown", None
    return "window", None


# ───────────────────────── 계정 고르기 · 넣기(② · 세 플랫폼 공통) ─────────────────────────
def _accounts_step(conn, p, acc_of, name_of, cat_of, kids_of, out):
    """acc_of: {video_id: 계정 key} · name_of: {key: 이름} · cat_of: {video_id: 분류} · kids_of: {video_id: bool} → (넣은 수, 까닭 Counter)"""
    vids = {v["id"]: v for v in ledger(p)}
    try:  # 광고 추정 영상은 계정 자동 추가의 근거로 안 씀(12/16 · 사용자 지시 · adflag.py · 채운 영상 원자료는 그대로)
        import adflag
        ads = adflag.applied(conn)
        n0 = len(vids)
        vids = {k: v for k, v in vids.items() if not adflag.flagged(p, {**v, "id": k}, ads)}
        adflag.note("double_check", n0 - len(vids))
    except Exception:
        pass
    tracked = _tracked(conn, p)
    ever = _ever(conn, p)
    groups = defaultdict(list)
    causes = defaultdict(int)
    for vid, v in vids.items():
        key = acc_of.get(vid)
        if not key:
            continue
        if key in tracked:
            old = conn.execute("SELECT cause FROM dc_videos WHERE platform=? AND id=?", (p, vid)).fetchone()
            if not (old and old[0]):
                c, fixed = _cause(conn, p, key, v, tracked[key])
                _vset(conn, p, vid, account=key, cause=c, note=fixed)
            continue
        groups[key].append(v)
    for c, n in conn.execute("SELECT cause, COUNT(*) FROM dc_videos WHERE platform=? AND cause IS NOT NULL GROUP BY cause", (p,)):
        causes[c] = n
    added = 0
    if OFF.exists() or (HERE / f"missed_fill_{p}.off").exists():
        return added, causes
    active = conn.execute("SELECT COUNT(*) FROM dc_accounts WHERE platform=? AND state='in'", (p,)).fetchone()[0]
    room = min(ADD_PER_DAY - _day_n(conn, p, "add"), SRC_CAP - active, _room(p))
    if p == "youtube":
        room = min(room, int((YT_UNITS_DAY - _units(conn)[1]) / YT_UNITS_PER_CH) - active)
    order = sorted(groups.items(), key=lambda kv: (-len(kv[1]), -max(x.get("views") or 0 for x in kv[1])))
    import suggest
    sc = None
    if p in ("youtube", "tiktok"):
        try:
            import taste
            sc = taste.Scorer(taste.build_profile(conn))
        except Exception:  # noqa: BLE001
            sc = None
    for key, vs in order:
        if room <= 0:
            break
        if key in ever or not suggest.valid_key(p, key):
            continue
        n, mx = len(vs), max(x.get("views") or 0 for x in vs)
        text = " ".join([name_of.get(key) or "", key] + [x.get("title") or "" for x in vs])
        if BAD_RE.search(text):
            _skip_acc(conn, p, key, name_of.get(key), "뉴스 · 정치 · 성인 · 재업로드 모음 같아 뺌", n, mx)
            continue
        if any(cat_of.get(x["id"]) == "25" for x in vs):
            _skip_acc(conn, p, key, name_of.get(key), "뉴스 · 정치 분류(25)", n, mx)
            continue
        if any(kids_of.get(x["id"]) for x in vs):
            _skip_acc(conn, p, key, name_of.get(key), "어린이용", n, mx)
            continue
        if p in ("youtube", "tiktok") and not _in_field(p, key, name_of.get(key), vs, sc):
            if conn.execute("SELECT 1 FROM dc_log WHERE date=? AND platform=? AND kind='field_out' AND key=?", (today(), p, key)).fetchone() is None:
                _mark(conn, p, "field_out", key)  # 목록에 안 넣음만(장부 · 원자료 그대로 · 다음 날 다시 봄 — 영상이 쌓여 분야로 들어오면 넣음)
            continue
        if p == "instagram":
            if _day_n(conn, p, "procheck") >= IG_PRO_DAY:
                break
            _mark(conn, p, "procheck", key)
            pro = suggest._ig_pro(conn, key, lambda s: None)
            if pro is not True:
                if pro is False:
                    _skip_acc(conn, p, key, name_of.get(key), "개인 계정(Graph 로 못 읽음)", n, mx)
                continue
            import celeb
            lv = celeb.check_ig(conn, key, "missed_fill")
            if lv:  # 연예인 · 유명인 · 뉴스 매체(12/21 사용자 결정) — 확실이든 의심이든 자동으로 안 넣음 · 까닭은 장부에
                _skip_acc(conn, p, key, name_of.get(key), ("연예인 · 유명인: " if lv == "out" else "연예인 의심: ") + celeb.ig_judge(conn, key)[1], n, mx)
                continue
        if _add(conn, p, key, name_of.get(key), f"놓친 영상 {n}개 · 최대 {mx:,}회", n, mx, out):
            added += 1
            room -= 1
            ever.add(key)
    conn.commit()
    return added, causes


def _units(conn):
    try:
        import alltime
        day = alltime.pt_date()
        total = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=?", (day,)).fetchone()[0]
        mine = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method LIKE 'dcheck:%'", (day,)).fetchone()[0]
        return total, mine
    except Exception:
        return 0, 0


# ───────────────────────── 플랫폼별 회차 ─────────────────────────
def youtube(conn, out=print):
    """08:45 YouTube 칸 끝 — videos.list 로 채우기 → 계정 넣기 · 까닭 세기 → 성장 판정 · 숫자 파일"""
    import alltime
    from yt import YT, QuotaExceeded
    ensure(conn)
    alltime.ensure(conn)
    res = {"filled": 0, "added": 0}
    total, mine = _units(conn)
    want = {v["id"]: v for v in ledger("youtube")}
    have = {r[0] for r in conn.execute("SELECT video_id FROM at_videos WHERE platform='youtube'")} if want else set()
    done = {r[0] for r in conn.execute("SELECT id FROM dc_videos WHERE platform='youtube' AND state IN ('gone','old','kids')")}
    need = [v for v in want if v not in have and v not in done]
    known = {r[0]: r[1] for r in conn.execute("SELECT id, account FROM dc_videos WHERE platform='youtube' AND account IS NOT NULL")}
    cat_of, kids_of, name_of = {}, {}, {}
    if need and total < STOP_TOTAL and mine + len(need) / 50 + 1 <= YT_UNITS_DAY:
        yt = YT(conn, bucket="dcheck")
        try:
            for i in range(0, len(need), 50):
                batch = need[i:i + 50]
                items = yt.get("videos", {"part": "snippet,statistics,contentDetails,status", "id": ",".join(batch)}).get("items", [])
                seen = set()
                for it in items:
                    vid = it.get("id")
                    seen.add(vid)
                    sn, st = it.get("snippet", {}), it.get("status", {})
                    cid = sn.get("channelId") or ""
                    cat_of[vid], kids_of[vid], name_of[cid] = sn.get("categoryId"), bool(st.get("madeForKids")), sn.get("channelTitle")
                    known[vid] = cid
                    views = alltime._int(it.get("statistics", {}).get("viewCount"))
                    if st.get("madeForKids"):
                        _vset(conn, "youtube", vid, account=cid, state="kids", views=views)
                        continue
                    if (sn.get("publishedAt") or "") < alltime.SINCE:
                        _vset(conn, "youtube", vid, account=cid, state="old", views=views)
                        continue
                    alltime._save_videos(conn, [it], cid, sn.get("channelTitle"), 0)
                    conn.execute("UPDATE at_videos SET src=? WHERE platform='youtube' AND video_id=? AND COALESCE(src,'')=''", (SRC, vid))
                    alltime._ensure_chan(conn, "youtube", cid, sn.get("channelTitle"), SRC)
                    _vset(conn, "youtube", vid, account=cid, state="filled", views=views)
                    res["filled"] += 1
                for vid in batch:
                    if vid not in seen:
                        _vset(conn, "youtube", vid, state="gone")
                conn.commit()
        except QuotaExceeded:
            log("YouTube 하루 한도 → 멈춤(내일 다시)", out)
        except Exception as e:  # noqa: BLE001
            log(f"YouTube 채우기 실패(기존 자료 그대로): {type(e).__name__}", out)
    elif need:
        log(f"YouTube 채우기 쉼(공용 합계 {total}/{STOP_TOTAL} · 이 일 {mine}/{YT_UNITS_DAY})", out)
    # 채널 이름 · 분류(이미 읽은 것)
    for vid, cid in known.items():
        name_of.setdefault(cid, None)
    for cid, t in conn.execute("SELECT channel_id, title FROM at_channels WHERE platform='youtube'"):
        if cid in name_of and not name_of[cid]:
            name_of[cid] = t
    for vid, cat in conn.execute("SELECT video_id, category FROM at_videos WHERE platform='youtube' AND src=?", (SRC,)):
        cat_of.setdefault(vid, cat)
    for vid, cid in conn.execute("SELECT video_id, channel_id FROM at_videos WHERE platform='youtube' AND video_id IN (%s)" % ",".join("?" * len(want)), list(want)) if want else []:
        known.setdefault(vid, cid)
    res["added"], res["causes"] = _accounts_step(conn, "youtube", {k: v for k, v in known.items() if v and v.startswith("UC")}, name_of, cat_of, kids_of, out)
    grow(conn, out)
    log(f"YouTube 채움 {res['filled']} · 새 채널 {res['added']}", out)
    return res


def tiktok_step(conn, out=print):
    """TikTok 칸(08:40 · 14:40) — yt-dlp 로 채우기(하루 20) → 계정 넣기 · 까닭 세기"""
    import alltime
    import blockflag
    import tt_reread
    ensure(conn)
    alltime.ensure(conn)
    res = {"filled": 0, "added": 0}
    want = {v["id"]: v for v in ledger("tiktok")}
    acc_of = {}
    for vid, v in want.items():
        m = re.search(r"tiktok\.com/@([A-Za-z0-9._]{1,40})/", v.get("url") or "")
        acc_of[vid] = (m.group(1) if m else str(v.get("account") or "")).lstrip("@").lower()
    have = {r[0] for r in conn.execute("SELECT video_id FROM at_videos WHERE platform='tiktok'")}
    done = {r[0] for r in conn.execute("SELECT id FROM dc_videos WHERE platform='tiktok' AND state IN ('gone','old')")}
    need = [v for v in want if v not in have and v not in done][:max(0, TT_READ_DAY - _day_n(conn, "tiktok", "read"))]
    if need and blockflag.stopped("tiktok"):
        log("TikTok 은 오늘 막힌 날이라 채우기 쉼", out)
        need = []
    fails = 0
    for i, vid in enumerate(need):
        if i:
            time.sleep(random.uniform(*tt_reread.PAUSE))
        _mark(conn, "tiktok", "read", vid)
        try:
            got = tt_reread.read_one(want[vid].get("url") or f"https://www.tiktok.com/@/video/{vid}")
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:160]
            if tt_reread.skip_why(msg):
                _vset(conn, "tiktok", vid, account=acc_of.get(vid), state="gone", note=tt_reread.skip_why(msg))
                continue
            if tt_reread.NET_RE.search(msg):
                break  # 인터넷 끊김 → 다음 칸
            if tt_reread.BLOCK_RE.search(msg):
                fails += 1
                if fails >= 2:
                    blockflag.stop("tiktok", "놓친 영상 채우기 " + msg[:100], out)
                    break
            continue
        au = re.sub(r"[^a-z0-9._]", "", (got.get("author") or acc_of.get(vid) or "").lower())
        if not au or got.get("views") is None:
            continue
        acc_of[vid] = au
        n = alltime.ingest_tt(conn, [{"id": vid, "author": au, "desc": got.get("desc"), "create": got.get("create"), "views": got["views"],
                                      "likes": got.get("likes"), "comments": got.get("comments"), "cover": got.get("cover")}], SRC)
        _vset(conn, "tiktok", vid, account=au, state="filled" if n else "old", views=got["views"])
        res["filled"] += n
    conn.commit()
    res["added"], res["causes"] = _accounts_step(conn, "tiktok", acc_of, {}, {}, {}, out)
    grow(conn, out)
    log(f"TikTok 채움 {res['filled']} · 새 계정 {res['added']}", out)
    return res


def instagram_step(conn, out=print):
    """IG 칸(08:50 · 12:50 · 16:50) — 영상 하나씩은 못 읽음 → 계정 넣기(프로 계정만 · 하루 확인 5호출) · 까닭 세기"""
    import blockflag
    import instagram
    ensure(conn)
    res = {"filled": 0, "added": 0}
    if instagram.paused() or instagram.gentle() or blockflag.stopped("instagram"):
        log("Instagram 쉬는 중 · 막힌 날 · 살살 모드라 계정 넣기 쉼", out)
        grow(conn, out)
        return res
    acc_of = {}
    for v in ledger("instagram"):
        a = str(v.get("account") or "").lstrip("@").lower()
        if re.fullmatch(r"[a-z0-9._]{1,30}", a):
            acc_of[v["id"]] = a
            _vset(conn, "instagram", v["id"], account=a, state="via_account", views=v.get("views"))
    res["added"], res["causes"] = _accounts_step(conn, "instagram", acc_of, {}, {}, {}, out)
    grow(conn, out)
    log(f"Instagram 새 계정 {res['added']}", out)
    return res


# ───────────────────────── ④ 성장: 21일 판정 · 먼저 읽기 · 숫자 파일 ─────────────────────────
def _caught(conn, p, key, since):
    """넣은 뒤 우리가 먼저(더블 체크 보강 아님) 잡은 큰 영상 수"""
    return conn.execute("""SELECT COUNT(*) FROM at_videos WHERE platform=? AND lower(channel_id)=lower(?) AND views>=?
                           AND published>=? AND COALESCE(src,'')<>?""", (p, key, BIG, since[:10], SRC)).fetchone()[0]


def grow(conn, out=print):
    import sources
    import suggest
    ensure(conn)
    cut = (now() - timedelta(days=DROP_DAYS)).isoformat(timespec="seconds")
    for p, key, added_at in conn.execute("SELECT platform, key, added_at FROM dc_accounts WHERE state='in'").fetchall():
        c = _caught(conn, p, key, added_at)
        conn.execute("UPDATE dc_accounts SET caught=? WHERE platform=? AND key=?", (c, p, key))
        if c or added_at > cut:
            continue
        try:
            L = sources.read_list()
            mine = [x for x in L if sources._key(x["entry"]) == sources._key(suggest.canon_url(p, key))]
        except Exception:
            continue
        if mine and MEMO not in str(mine[0].get("memo") or ""):
            conn.execute("UPDATE dc_accounts SET state='keep', why='사람이 목록에서 바꿈 · 자동으로 안 뺌' WHERE platform=? AND key=?", (p, key))
            continue
        try:
            if mine and not sources.remove_entry(suggest.canon_url(p, key)):
                continue
        except Exception:
            continue
        suggest._deactivate(conn, p, key)  # 모은 기록은 남김
        conn.execute("UPDATE dc_accounts SET state='out', out_at=?, why=? WHERE platform=? AND key=?",
                     (now().isoformat(timespec="seconds"), f"{DROP_DAYS}일 동안 큰 영상 0 → 뺌", p, key))
        _mark(conn, p, "out", key)
        log(f"{p} {key}: {DROP_DAYS}일 동안 큰 영상 0 → 목록에서 뺌", out)
    conn.commit()
    write_stats(conn)


def hot(conn, p):
    """넣은 뒤 큰 영상을 자주 먼저 잡은 계정(먼저 읽기) — {key}"""
    try:
        return {r[0] for r in conn.execute("SELECT key FROM dc_accounts WHERE platform=? AND state IN ('in','keep') AND caught>=?", (p, HOT_MIN))}
    except sqlite3.Error:
        return set()


def write_stats(conn):
    st = {"updated": now().isoformat(timespec="minutes"), "from": "계정 추적 missed_fill.py", "big_views": BIG, "drop_days": DROP_DAYS,
          "rules": {"add_per_day": ADD_PER_DAY, "source_cap": SRC_CAP, "yt_units_day": YT_UNITS_DAY, "tt_read_day": TT_READ_DAY}, "platforms": {}}
    led = ledger()
    for p in PLATS:
        q = lambda sql, *a: conn.execute(sql, (p,) + a).fetchone()[0]  # noqa: E731
        st["platforms"][p] = {
            "ledger": sum(1 for v in led if v["platform"] == p),
            "filled_videos": q("SELECT COUNT(*) FROM dc_videos WHERE platform=? AND state='filled'"),
            "gone_or_old": q("SELECT COUNT(*) FROM dc_videos WHERE platform=? AND state IN ('gone','old','kids')"),
            "added_total": q("SELECT COUNT(*) FROM dc_accounts WHERE platform=? AND state IN ('in','keep','out')"),
            "added_today": q("SELECT COUNT(*) FROM dc_log WHERE platform=? AND kind='add' AND date=?", today()),
            "active": q("SELECT COUNT(*) FROM dc_accounts WHERE platform=? AND state IN ('in','keep')"),
            "removed": q("SELECT COUNT(*) FROM dc_accounts WHERE platform=? AND state='out'"),
            "skipped_accounts": q("SELECT COUNT(*) FROM dc_accounts WHERE platform=? AND state='skip'"),
            "caught_new": q("SELECT COALESCE(SUM(caught),0) FROM dc_accounts WHERE platform=?"),
            "tracked_miss_causes": dict(conn.execute("SELECT cause, COUNT(*) FROM dc_videos WHERE platform=? AND cause IS NOT NULL GROUP BY cause", (p,)).fetchall()),
            "deep_fixed": q("SELECT COUNT(*) FROM dc_log WHERE platform=? AND kind='deep'"),
        }
    try:
        tmp = STATS.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(STATS)
    except OSError:
        pass
    return st


if __name__ == "__main__":
    import sys
    c = sqlite3.connect(HERE / "data" / "tracker.db", timeout=60)
    arg = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if arg == "youtube":
        print(youtube(c))
    elif arg == "tiktok":
        print(tiktok_step(c))
    elif arg == "instagram":
        print(instagram_step(c))
    else:
        ensure(c)
        print(json.dumps(write_stats(c), ensure_ascii=False, indent=1))
