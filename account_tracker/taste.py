"""우리 취향 지문 · ★ 우리 취향 점수 (2026-12-08 · 총괄 · 사용자 지시 '우리 팀과 관련 있는 인기 영상 찾기' · 비용 0 · 호출 0)

재료(모두 맥 안 · git 밖 · 외부에 평문으로 올리지 않음):
- 루트 `틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md`: 좋아요 · 즐겨찾기 해시태그 순위 · 팔로잉(§A) · 좋아요/즐겨찾기 계정(§B)
- 루트 `인스타_저장목록_분석_2026-12-07.md` · `인스타_저장목록_추적나눔_2026-12-07.txt`: 저장 컬렉션 해시태그 · 저장 계정([A][B][C])
- 이미 모은 그 계정들 영상(tt_videos · ig_media · videos)의 제목 해시태그 · 길이
- 화면의 '👍 우리 취향' 표시(taste_vote 표 · 있으면)
우리 팀 영상은 지문에서 빼고 '우리 스타일'(our_style)로 따로 둬요.

점수(0~3 · 소수 1자리) = 내용(해시태그 · IP 겹침 · 최대 1.6) + 길이(12~33초 0.5 · 8~60초 0.25) + 계정(좋아요/저장 계정 0.9 · 팔로잉 0.6 · 👍 받은 계정 0.9)
★ = 점수 2.2 이상 3 · 1.5 이상 2 · 0.8 이상 1 · 그 밖 0.
"""
import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "taste_profile.json"
DB = HERE / "data" / "tracker.db"
TT_MD = ROOT / "틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md"
IG_MD = ROOT / "인스타_저장목록_분석_2026-12-07.md"
IG_SPLIT = ROOT / "인스타_저장목록_추적나눔_2026-12-07.txt"
SEED_MD = ROOT / "market_ext" / "우리분야_해시태그.md"
AUTO_MAX_SHARE = 0.3  # 자동 학습 몫 상한(학습 태그 전체 중 · 12/21 총괄)
KST = timezone(timedelta(hours=9))

GENERIC = {"fyp", "foryou", "foryoupage", "fy", "fypシ", "viral", "trending", "reels", "reel", "explore", "explorepage", "tiktok", "shorts", "short",
           "youtubeshorts", "funny", "fun", "music", "video", "xyzbca", "capcut", "instagram", "insta", "follow", "like", "parati", "trend",
           "relatable", "comedy", "humor", "lol", "foryourpage", "fypage", "4u", "fyppp", "fypviral", "new", "art", "artist", "family"}
# 이름으로 쓰는 IP · 형식 낱말(제목에 해시태그 없이 나와도 잡음 · 띄어쓰기 무시)
IP_TEXT = {"roblox": "roblox", "minecraft": "minecraft", "poppyplaytime": "poppyplaytime", "huggywuggy": "huggywuggy", "gartenofbanban": "gartenofbanban",
           "fnaf": "fivenightsatfreddy", "backrooms": "backrooms", "wednesday": "wednesday", "enid": "enid", "doors": "robloxdoors",
           "99nightsintheforest": "99nightsintheforest", "dandysworld": "dandysworld", "stealabrainrot": "stealabrainrot", "forsaken": "forsaken",
           "nostalgia": "nostalgia", "ogroblox": "oldroblox", "skibidi": "skibidi", "brainrot": "brainrot", "로블록스": "로블록스", "마인크래프트": "마인크래프트",
           "애니메이션": "애니메이션"}
HASH_RE = re.compile(r"#([0-9A-Za-z_À-ɏЀ-ӿ぀-ヿ㐀-鿿가-힣]{2,60})")
OWN_TT = {"@ghs_korea"}
OWN_IG = {"ghs.contents2026"}


def _norm(t):
    return re.sub(r"[\s_\-·.]+", "", (t or "").lower())


def hashtags(text):
    return [h.lower() for h in HASH_RE.findall(text or "")]


BRACKET_RE = re.compile(r"[【《\[「『]([^】》\]」』]{2,20})[】》\]」』]")


def topic_words(text):
    """해시태그 + 【주제어】《작품명》 + IP 이름(빌리 · 도우인 제목용)"""
    out = set(hashtags(text))
    out |= {_norm(m) for m in BRACKET_RE.findall(text or "") if _norm(m)}
    nt = _norm(text)
    out |= {name for key, name in IP_TEXT.items() if _ip_ok(key) and key in nt}
    return out


def _ip_ok(key):
    return len(key) >= 5 or (not key.isascii() and len(key) >= 3)


def _brand(t):
    """우리 팀 이름 태그(gh's · ghs…)는 닮음 재료에서 빼요"""
    return t.startswith("gh's") or t.startswith("ghs") or t in ("gh", "ghsanimation")


def _read(p):
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def _tt_md():
    """→ (태그 가중치 Counter, {계정: 무게})"""
    s = _read(TT_MD)
    tags = Counter()
    m = re.search(r"해시태그 상위 = (.+)", s)
    if m:
        line = m.group(1).split("\n")[0]
        for name, n in re.findall(r"([0-9A-Za-z/_]+)\((\d+)\)", line):
            for t in name.split("/"):
                tags[t.lower()] += int(n)
        tail = line.split("·")[-6:]
        for part in tail:
            for t in re.findall(r"[a-z][a-z0-9]{3,}", part.lower()):
                if t not in tags:
                    tags[t] += 6  # 순위에는 있지만 수가 안 적힌 것(작게)
    for t in ("nostalgia", "ogroblox", "childhood", "edit", "oldroblox"):  # 즐겨찾기 성격(향수 · 편집)
        tags[t] += 12
    acc = {}
    sec = None
    for ln in s.splitlines():
        if ln.startswith("### A."):
            sec = "A"
            continue
        if ln.startswith("### B."):
            sec = "B"
            continue
        if ln.startswith("### ") or ln.startswith("## "):
            sec = None if not ln.startswith("### 0") else None
            continue
        if sec == "A" and ln.strip():
            for h in ln.split():
                acc.setdefault("@" + h.lower(), 0.6)
        elif sec == "B" and ln.strip():
            w = 0.9 if ln.startswith("2번") else 0.75
            for h in ln.split(":", 1)[-1].split():
                acc["@" + h.lower()] = max(acc.get("@" + h.lower(), 0), w)
    return tags, acc


def _ig_md():
    s = _read(IG_MD)
    tags = Counter()
    for ln in s.splitlines():
        if "해시태그" in ln:
            for t, n in re.findall(r"#([^\s#·()]+) (\d+)", ln):
                tags[t.lower()] += int(n)
    acc = {}
    for ln in _read(IG_SPLIT).splitlines():
        m = re.match(r"\[([ABC])\]\s+(\S+)\t(\d+)", ln)
        if m:
            g, h, n = m.group(1), m.group(2).lower(), int(m.group(3))
            acc[h] = 0.9 if (n >= 2 or g == "A") else 0.7
    return tags, acc


def _seed_tags():
    out = {}
    for ln in _read(SEED_MD).splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 4 and c[0].startswith("#") and c[-1] in ("1", "2"):
            out[c[0][1:].lower()] = 1 if c[-1] == "1" else 2
    return out


def _has(conn, t):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None


VOTE_PLATS = ("youtube", "tiktok", "instagram")
VOTE_ID = re.compile(r"[0-9A-Za-z_-]{3,40}")


def ensure_vote(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS taste_vote (platform TEXT, video_id TEXT, author TEXT, text TEXT, vote INTEGER, at TEXT,
        PRIMARY KEY (platform, video_id))""")
    conn.commit()


def _lookup(conn, platform, vid):
    """맥 DB 에서 영상 글 · 작성자 찾기(화면이 보낸 글은 믿지 않음) → (author, text) 또는 None"""
    q = {"youtube": ["SELECT c.handle, v.title || ' ' || COALESCE(v.tags, '') FROM videos v LEFT JOIN channels c ON c.channel_id = v.channel_id WHERE v.video_id=?"],
         "tiktok": ["SELECT handle, title FROM tt_videos WHERE video_id=?", "SELECT '@' || author, title FROM tt_tag_video WHERE video_id=?"],
         "instagram": ["SELECT handle, caption FROM ig_media WHERE media_id=?", "SELECT NULL, caption FROM ig_tag_media WHERE media_id=?"]}[platform]
    for sql in q:
        try:
            r = conn.execute(sql, (vid,)).fetchone()
        except sqlite3.Error:
            r = None
        if r:
            return (r[0] or "").lower() or None, (r[1] or "")[:600]
    return None


def vote(conn, platform, vid, on):
    """👍 우리 취향(⑥ · 맥 서버 · 로그인 뒤만) → True/False(모르는 영상). 지문은 다음 화면 자료 만들 때 반영."""
    if platform not in VOTE_PLATS or not isinstance(vid, str) or not VOTE_ID.fullmatch(vid) or not isinstance(on, bool):
        return False
    ensure_vote(conn)
    found = _lookup(conn, platform, vid)
    if not found:
        return False
    author, text = found
    conn.execute("""INSERT INTO taste_vote (platform, video_id, author, text, vote, at) VALUES (?,?,?,?,?,?)
        ON CONFLICT(platform, video_id) DO UPDATE SET vote=excluded.vote, at=excluded.at""",
                 (platform, vid, author, text, 1 if on else 0, datetime.now(KST).strftime("%Y-%m-%d %H:%M")))
    conn.commit()
    return True


def voted(conn):
    """화면 표시용 ['platform:id', …] (👍 켠 것만)"""
    if not _has(conn, "taste_vote"):
        return []
    return [f"{p}:{v}" for p, v in conn.execute("SELECT platform, video_id FROM taste_vote WHERE vote=1")]


def _votes(conn):
    if not _has(conn, "taste_vote"):
        return []
    return conn.execute("SELECT platform, video_id, author, text, at FROM taste_vote WHERE vote=1").fetchall()


YT_SUB_TAG_W = 0.4   # YouTube 구독 채널 영상 태그(채널 수로 셈) 무게 · TikTok 팔로잉 실제 태그 0.8 의 절반(12/15 · 사용자 승인 · 설계 §8)
YT_SUB_ACC = 0.3     # YouTube 구독 채널 영상 계정 몫 · TikTok 팔로잉 0.6 의 절반(구독 채널이 이번 달 YouTube 줄의 64% 라 0.6 이면 가르는 힘이 약해짐)


def _yt_subs(conn):
    """channels.txt 의 YouTube 구독 묶음(맨 위 ~ '# TikTok' 앞 · '우리팀:' 줄 빼고) → {channel_id} (12/15 · 12/7 구독 목록이 취향에 안 들어가던 빈틈)"""
    try:
        lines = (HERE / "channels.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    subs = set()
    for ln in lines:
        if ln.startswith("# TikTok"):
            break
        ln = ln.strip()
        if ln.startswith("https://www.youtube.com/"):
            subs.add(ln)
    if not subs or not _has(conn, "channels"):
        return set()
    return {cid for cid, entry, own in conn.execute("SELECT channel_id, entry, own FROM channels") if (entry or "").strip() in subs and not own}


YT_LIKE_ACC = (0.4, 0.5)  # YouTube 좋아요 · 저장 목록 채널 몫(1개 · 2개 이상) · 구독 몫(0.3)과 더하되 0.6 상한(12/15 · TikTok 좋아요 0.75/0.9 보다 낮게 · 구독과 같은 까닭)
YT_LIKE_TAG_W = 0.6       # 좋아요 · 저장 영상 제목 태그(채널 수로 셈) · 구독 0.4 보다 강하게 · TikTok 좋아요 계정 0.8 보다 약하게


def _yt_likes(conn):
    """팀 YouTube 계정의 좋아요 · 나중에 볼 · 영상 재생목록(yt_saved.py · 우리 팀 · 음악 목록 빼고)
    → ({channel_id: 좋아요 수}(추적 중인 채널만 · 점수는 channel_id 로 매김), Counter(제목 태그 · 채널 수로 셈))"""
    if not _has(conn, "yt_saved"):
        return {}, Counter()
    import yt_saved
    tk = yt_saved.tracked_keys(conn)
    cnt, per = Counter(), {}
    for ch, title in conn.execute("SELECT channel, title FROM yt_saved WHERE own=0 AND list NOT LIKE '음악:%'"):
        k = ch if ch.startswith("UC") else ch.lower()
        per.setdefault(k or "?", set()).update(hashtags(title or ""))
        if k in tk:
            cnt[tk[k]] += 1
    tags = Counter()
    for st in per.values():
        tags.update(st)
    return dict(cnt), tags


def build_profile(conn, auto=True):
    tt_tags, tt_acc = _tt_md()
    ig_tags, ig_acc = _ig_md()
    try:  # 사용자 개인 인스타 저장 · 좋아요 새것(인스타_내저장_갱신/ · 맥에만 · 12/8) → 계정 몫(저장 0.9 · 좋아요 0.7 · 2번 넘으면 1) · 태그 · 원본 오디오
        import ig_mysave
        ms_acc, ms_tags, ms_audio = ig_mysave.taste_parts()
    except Exception:
        ms_acc, ms_tags, ms_audio = {}, Counter(), Counter()
    try:  # 내 계정 목록 주 1회 최신화(my_lists.py · 12/15 · 비서2 수요일) — TikTok 팔로잉 · 좋아요 · 즐겨찾기 · IG 팔로잉 새것 → 계정 몫(문서와 같은 무게 · 큰 쪽)
        import my_lists
        for h, w in my_lists.follows(conn, "tiktok").items():
            tt_acc[h] = max(tt_acc.get(h, 0), w)
        for h, w in my_lists.follows(conn, "instagram").items():
            ig_acc[h.lstrip("@")] = max(ig_acc.get(h.lstrip("@"), 0), w)
    except Exception:
        pass
    ms_only = {h for h in ms_acc if h not in ig_acc}  # 개인 저장에서만 온 계정(가벼운 취향에서는 그 계정 태그도 뺌 · 12/8 보안 점검)
    for h, w in ms_acc.items():
        if h not in OWN_IG:
            ig_acc[h] = max(ig_acc.get(h, 0), w)
    seeds = _seed_tags()
    col_ms = Counter()  # 위 col 가운데 개인 저장 계정 몫(가벼운 취향에서 뺄 것)
    col = Counter()   # 좋아요 · 저장 계정들의 실제 영상 해시태그(계정 수로 셈 · 한 계정이 몰아 쓴 것 줄임)
    durs = []
    own_tags, own_durs, own_titles = Counter(), [], []
    if _has(conn, "tt_videos"):
        per = {}
        for h, title, d in conn.execute("SELECT handle, title, duration_s FROM tt_videos"):
            h = (h or "").lower()
            if h in OWN_TT:
                own_tags.update(set(hashtags(title)))
                own_titles.append(title or "")
                if d:
                    own_durs.append(d)
                continue
            if h in tt_acc:
                per.setdefault(h, set()).update(hashtags(title))
                if d and 3 <= d <= 600:
                    durs.append(d)
        for s in per.values():
            col.update(s)
    if _has(conn, "ig_media"):
        per = {}
        for h, cap in conn.execute("SELECT handle, caption FROM ig_media"):
            h = (h or "").lower()
            if h in OWN_IG:
                own_tags.update(set(hashtags(cap)))
                own_titles.append(cap or "")
                continue
            if h in ig_acc:
                per.setdefault(h, set()).update(hashtags(cap))
        for h, s in per.items():
            col.update(s)
            if h in ms_only:
                col_ms.update(s)
    if _has(conn, "videos") and _has(conn, "channels"):
        try:
            for title, tags, d in conn.execute("""SELECT v.title, v.tags, v.duration_s FROM videos v JOIN channels c ON c.channel_id = v.channel_id
                                                 WHERE c.own = 1 AND v.is_short = 1"""):
                try:
                    tl = json.loads(tags) if tags else []
                except ValueError:
                    tl = (tags or "").split(",")
                own_tags.update(set(hashtags(title)) | {str(t).lower().replace(" ", "") for t in tl if t})
                own_titles.append(title or "")
                if d:
                    own_durs.append(d)
        except sqlite3.Error:
            pass
    # 화면에서 넣어 학습한 채널(2026-12-08 · '학습' 가중치 · 우리 팀 · 실패 · 목록에서 뺀 것은 제외) → 그 채널 영상의 태그 · IP + 계정 점수
    # YouTube 구독 채널(12/15 · TikTok 팔로잉과 같은 길 · 우리 팀은 our_style 로만) → 그 채널 영상 태그(채널 수) + 계정 몫
    ys, yacc = Counter(), {}
    subs = _yt_subs(conn) if _has(conn, "videos") else set()
    if subs:
        per = {}
        for cid, title, tags in conn.execute("SELECT channel_id, title, tags FROM videos"):
            if cid in subs:
                try:
                    tl = json.loads(tags) if tags else []
                except ValueError:
                    tl = (tags or "").split(",")
                per.setdefault(cid, set()).update(set(hashtags(title or "")) | {str(t).lower().replace(" ", "") for t in tl if t})
        for st in per.values():
            ys.update(st)
        yacc = {cid.lower(): YT_SUB_ACC for cid in subs}
    try:  # 새 구독(my_lists · 추적 중인 채널만 점수에 · 나머지는 후보)
        import my_lists
        import yt_saved
        tk = yt_saved.tracked_keys(conn)
        for h in my_lists.follows(conn, "youtube"):
            if h in tk:
                yacc[tk[h].lower()] = max(yacc.get(tk[h].lower(), 0), YT_SUB_ACC)
    except Exception:
        pass
    ylike, ylt = _yt_likes(conn)  # 좋아요 · 저장(12/15) → 계정 몫은 구독과 더해 0.6 상한
    for cid, n in ylike.items():
        k = cid.lower()
        yacc[k] = round(min(0.6, yacc.get(k, 0) + YT_LIKE_ACC[1 if n >= 2 else 0]), 2)
    try:
        import learnlog
        L = learnlog.learned(conn)
        LA = learnlog.learned_auto(conn) if auto else {}
    except Exception:
        L, LA = {}, {}

    def _parts(L):
        """학습 채널 묶음 L → (태그 Counter · 계정 몫 · 빌리/도우인 태그) — 사람 학습 · 자동 학습 둘 다 같은 셈(12/21)"""
        lt, lacc = Counter(), {}
        if L.get("tiktok") and _has(conn, "tt_videos"):
            on = {r[0].lower() for r in conn.execute("SELECT handle FROM tt_accounts WHERE active=1 AND own=0")}
            per = {}
            for h, title in conn.execute("SELECT handle, title FROM tt_videos"):
                h = (h or "").lower()
                if h in L["tiktok"] and h in on and h not in OWN_TT:
                    per.setdefault(h, set()).update(hashtags(title))
            for h, st in per.items():
                lt.update(st)
                lacc[f"tiktok:{h}"] = 0.8
        if L.get("instagram") and _has(conn, "ig_media"):
            on = {r[0].lower() for r in conn.execute("SELECT handle FROM ig_accounts WHERE active=1 AND own=0")}
            per = {}
            for h, cap in conn.execute("SELECT handle, caption FROM ig_media"):
                h = (h or "").lower()
                if h in L["instagram"] and h in on and h not in OWN_IG:
                    per.setdefault(h, set()).update(hashtags(cap))
            for h, st in per.items():
                lt.update(st)
                lacc[f"instagram:{h}"] = 0.8
        if L.get("instagram") and _has(conn, "ig_personal"):  # 개인 계정(부계정으로 읽음 · 캡션 태그 없음) → 계정 몫만
            for (h,) in conn.execute("SELECT handle FROM ig_personal WHERE private=0"):
                if h in L["instagram"] and h not in OWN_IG:
                    lacc.setdefault(f"instagram:{h}", 0.8)
        if L.get("youtube") and _has(conn, "videos") and _has(conn, "channels"):
            try:
                on = {r[0] for r in conn.execute("SELECT channel_id FROM channels WHERE active=1 AND own=0 AND entry NOT LIKE 'auto:%'")}
                per = {}
                for cid, title, tags in conn.execute("SELECT channel_id, title, tags FROM videos"):
                    if cid in on and (cid or "").lower() in L["youtube"]:
                        try:
                            tl = json.loads(tags) if tags else []
                        except ValueError:
                            tl = (tags or "").split(",")
                        per.setdefault(cid, set()).update(set(hashtags(title)) | {str(t).lower().replace(" ", "") for t in tl if t})
                for cid, st in per.items():
                    lt.update(st)
                    lacc[f"youtube:{cid.lower()}"] = 0.8
            except sqlite3.Error:
                pass
        ct = Counter()  # 빌리빌리 · 도우인 학습 채널(12/8 · 총괄): 영상 제목(한국어 풀이 있으면 같이) 해시태그 · 【주제어】 · IP 이름 → 채널 수 × 3
        if (L.get("bilibili") or L.get("douyin")) and _has(conn, "cn_videos") and _has(conn, "cn_channels"):
            try:
                ko = {}
                if _has(conn, "ko_titles"):
                    import ko_title
                    ko = {h: k for h, k in conn.execute("SELECT h, ko FROM ko_titles")}
                per = {}
                for plat, url, title in conn.execute("SELECT c.platform, c.url, v.title FROM cn_videos v JOIN cn_channels c ON c.cid = v.cid"):
                    key = (url or "").lower()
                    if key not in (L.get(plat) or set()):
                        continue
                    t = title or ""
                    k = ko.get(ko_title._h(t.strip())) if ko and t else None
                    per.setdefault((plat, key), set()).update(topic_words(t + " " + (k or "")))
                for (plat, key), st in per.items():
                    ct.update(st)
                    lacc[f"{plat}:{key}"] = 0.8
            except Exception:
                pass
        lt.update(ct)
        return lt, lacc, ct

    lt, lacc, ct = _parts(L)
    la, _lacc_auto, _ct_auto = _parts(LA) if any(LA.values()) else (Counter(), {}, Counter())  # 자동 학습: 계정 몫은 버림(자기 참조 막기)
    votes = _votes(conn)
    vt, vacc = Counter(), {}
    own_yt = set()
    if _has(conn, "channels"):
        try:
            own_yt = {r[0].lower() for r in conn.execute("SELECT channel_id FROM channels WHERE own=1")}
        except sqlite3.Error:
            pass
    for plat, vid, author, text, at in votes:
        au = (author or "").lower()
        if au in OWN_IG or au in own_yt or ("@" + au.lstrip("@")) in OWN_TT:
            continue  # 우리 팀 영상에 누른 👍 는 지문에 넣지 않음(팀 자료는 our_style 로만 · 12/8 보안 점검)
        vt.update(set(hashtags(text)))
        if author:
            vacc[(plat, author.lower())] = 0.9
    raw = Counter()
    for t, n in tt_tags.items():
        raw[t] += n * 1.0
    for t, n in ig_tags.items():
        raw[t] += n * 1.0
    for t, n in ms_tags.items():  # 내 저장 새것 캡션 태그(게시물 수 · 기준 목록 태그와 같은 무게)
        raw[t] += n * 1.0
    for t, n in col.items():
        raw[t] += n * 0.8
    for t, n in ys.items():  # YouTube 구독 채널 태그(12/15)
        raw[t] += n * YT_SUB_TAG_W
    for t, n in ylt.items():  # YouTube 좋아요 · 저장 영상 제목 태그(12/15)
        raw[t] += n * YT_LIKE_TAG_W
    for t, n in vt.items():
        raw[t] += n * 6
    for t, n in lt.items():  # 학습 채널: 채널 수로 셈 × 3 (좋아요 계정 실제 태그 0.8 보다 강하게 · 👍 6 보다 약하게)
        raw[t] += n * 3
    auto_share, auto_f = 0.0, 1.0
    if la:  # 자동 학습(12/21): 채널 수 × 1 · 학습 태그 전체(사람 ×3 + 자동)의 AUTO_MAX_SHARE 까지만 — 넘으면 자동 몫을 줄여 맞춤
        h_sum, a_sum = sum(lt.values()) * 3, float(sum(la.values()))
        cap = AUTO_MAX_SHARE / (1 - AUTO_MAX_SHARE) * h_sum
        auto_f = min(1.0, cap / a_sum) if a_sum else 1.0
        for t, n in la.items():
            raw[t] += n * auto_f
        auto_share = round(a_sum * auto_f / (h_sum + a_sum * auto_f), 3) if (h_sum + a_sum * auto_f) else 0.0
    for t, p in seeds.items():
        raw[t] += 10 if p == 1 else 5
    for g in list(raw):
        if g in GENERIC or len(g) < 2:
            del raw[g]
    lite_raw = raw.copy()  # 보기 사본용 가벼운 취향: 개인 저장(인스타_내저장_갱신) 몫은 빼요
    for t, n in list(ms_tags.items()) + [(t, n * 0.8) for t, n in col_ms.items()]:
        if t in lite_raw:
            lite_raw[t] -= n * 1.0
            if lite_raw[t] <= 1e-9:
                del lite_raw[t]
    for t in list(lite_raw):
        if _brand(t) or (t.isdigit() and len(t) >= 4):  # 연도 같은 숫자 태그는 대시보드 글자 포함 비교에서 너무 많이 걸려서 뺌
            del lite_raw[t]
    top = raw.most_common(120)
    mx = math.log1p(top[0][1]) if top else 1
    tags = {t: round(math.log1p(n) / mx, 3) for t, n in top}
    sd = sorted(durs)
    dur = {"lo": 12, "hi": 33, "med": 19, "basis": "좋아요 영상 길이(분석 문서 25~75%)"}
    m = re.search(r"중간값 (\d+)초\(25%~75% = (\d+)~(\d+)초\)", _read(TT_MD))
    if m:
        dur.update(med=int(m.group(1)), lo=int(m.group(2)), hi=int(m.group(3)))
    if len(sd) >= 20:
        dur["collected"] = {"lo": sd[len(sd) // 4], "hi": sd[3 * len(sd) // 4], "med": sd[len(sd) // 2], "n": len(sd)}
    od = sorted(own_durs)
    ous = Counter({t: n for t, n in own_tags.items() if t not in GENERIC and len(t) >= 3 and n >= 3 and not _brand(t)})  # 영상 3개 이상에 쓴 태그만(한 영상 태그 몰아쓰기 줄임)
    oip = Counter()
    for t in own_titles:
        nt = _norm(t)
        for key, name in IP_TEXT.items():
            if _ip_ok(key) and key in nt:
                oip[name] += 1
    otop = ous.most_common(40)
    omx = math.log1p(max([n for _, n in otop] + list(oip.values()) + [1]))
    us_w = {t: round(math.log1p(n) / omx, 3) for t, n in otop}
    us_ip = {name: round(math.log1p(n) / omx, 3) for name, n in oip.most_common(12) if n >= 2}
    ltop = lite_raw.most_common(300)
    lmx = math.log1p(ltop[0][1]) if ltop else 1
    lite_tags = {t: round(math.log1p(n) / lmx, 3) for t, n in ltop}
    prof = {
        "built": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "rule": "좋아요 · 즐겨찾기 · IG 저장 해시태그 + 그 계정들 실제 영상 해시태그(계정 수) + 우리 분야 레퍼런스 태그 + 👍 표시 + YouTube 구독 채널 태그(채널 수 × 0.4 · 계정 0.3 · 12/15) + YouTube 좋아요 · 저장 목록(제목 태그 채널 수 × 0.6 · 계정 0.4/2개↑ 0.5 · 구독과 더해 0.6 상한 · 12/15) + 화면에서 학습시킨 채널(×3 · 계정 0.8) + 자동 학습(성과로 통과한 자동 추가 · ×1 · 학습 태그의 30% 까지 · 계정 몫 없음 · 12/21) → log 가중치(가장 큰 것 1) · 우리 팀 영상은 빼고 our_style 로 따로",
        "sources": {"tt_md_tags": len(tt_tags), "ig_md_tags": len(ig_tags), "collected_tags": len(col), "seed_tags": len(seeds),
                    "tt_accounts": len(tt_acc), "ig_accounts": len(ig_acc), "votes": len(votes), "learned": len(lacc), "learned_tags": len(lt), "auto_learned": sum(len(v) for v in LA.values()) if LA else 0, "auto_tags": len(la), "auto_share": auto_share, "auto_factor": round(auto_f, 3),
                    "yt_sub_channels": len(subs), "yt_sub_tags": len(ys), "yt_like_channels": len(ylike), "yt_like_tags": len(ylt), "mysave_accounts": len(ms_acc), "mysave_tags": len(ms_tags), "mysave_audio": len(ms_audio)},
        "tags": tags,
        "ip_text": IP_TEXT,
        "audio": [a for a, _ in ms_audio.most_common(30)],  # 내 저장 원본 오디오(참고 · 모은 영상에 오디오 이름이 있으면 맞춰 볼 몫)
        "duration": dur,
        "accounts": {"tiktok": tt_acc, "instagram": ig_acc, "youtube": yacc, "voted": {f"{p}:{a}": w for (p, a), w in vacc.items()}, "learned": lacc},
        "our_style": {"tags": [t for t, _ in own_tags.most_common(25) if t not in GENERIC], "duration_med": od[len(od) // 2] if od else None, "n_dur": len(od),
                      "weights": us_w, "ips": us_ip, "n_titles": len(own_titles)},
        "lite_tags": lite_tags,
        "china_tags": {t: round(math.log1p(n) / math.log1p(max(ct.values())), 3) for t, n in ct.most_common(60)} if ct else {},
    }
    return prof


def save_profile(prof):
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(prof, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)


def load_profile():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# 우리 분야 IP(12/16 · 사용자 '마인크래프트 · 로블록스 · 프레디 · 파피 · 오징어게임 · 케데헌 · GTA · 댄디 · 99밤') — 태그 · 제목에서 알아봄
CORE_W = 0.6   # 취향 자료에 무게가 없을 때 쓰는 무게
CORE_IP = {
    "minecraft": {"tags": ["마인크래프트", "마크", "minecraftanimation", "minecraftmemes"], "title": [r" minecraft ", r" 마인크래프트 "]},
    "roblox": {"tags": ["로블록스", "robloxanimation", "robloxedit"], "title": [r" roblox ", r" 로블록스 "]},
    "fnaf": {"tags": ["fivenightsatfreddys", "freddyfazbear", "freddy"], "title": [r" fnaf ", r" freddy ", r" five nights at freddy", r" 프레디 "]},
    "poppyplaytime": {"tags": ["poppy", "huggywuggy"], "title": [r" poppy playtime ", r" huggy wuggy ", r" 파피 플레이타임 "]},
    "squidgame": {"tags": ["오징어게임"], "title": [r" squid game ", r" 오징어 ?게임 "]},
    "kpopdemonhunters": {"tags": ["케데헌", "demonhunters", "kpopdemonhunter"], "title": [r" k ?pop demon hunters? ", r" 케데헌 ", r" 케이팝 데몬 헌터스 "]},
    "gta": {"tags": ["gta6", "gtav", "gta5", "grandtheftauto"], "title": [r" gta ", r" gta ?[56v] ", r" grand theft auto "]},
    "dandysworld": {"tags": ["dandy"], "title": [r" dandy'?s world ", r" 댄디 ?월드 "]},
    "99nightsintheforest": {"tags": ["99nights", "99밤"], "title": [r" 99 nights ", r" 99 ?밤 "]},
}


class Scorer:
    def __init__(self, prof):
        self.p = prof or {}
        self.tags = self.p.get("tags") or {}
        self.ip = {_norm(v): k for k, v in (self.p.get("ip_text") or {}).items()}
        a = self.p.get("accounts") or {}
        self.acc = {"tiktok": a.get("tiktok") or {}, "instagram": a.get("instagram") or {}, "youtube": a.get("youtube") or {}}
        self.voted = a.get("voted") or {}
        self.learned = a.get("learned") or {}
        self.dur = self.p.get("duration") or {"lo": 12, "hi": 33}
        us = self.p.get("our_style") or {}
        self.us = us.get("weights") or {}
        self.us_ip = us.get("ips") or {}
        self.us_med = us.get("duration_med")
        self.ipk = {k: v for k, v in (self.p.get("ip_text") or {}).items() if _ip_ok(k)}

    def like_us(self, platform, title="", tags=None, duration=None):
        """🎯 우리 채널과 닮음(12/8 · ★ 와 따로) → (점수 0~3 · 소수 1자리 또는 None, 🎯 0~3, 겹친 태그 · IP 최대 3)
        = 우리 팀 영상 태그 · IP 겹침(가장 큰 것 1 + 나머지 0.5 · 최대 1.8) + 길이(우리 중간값의 0.6~1.6배 0.7 · 0.35~3배 0.35 · 겹친 게 있을 때만)"""
        if not self.us and not self.us_ip:
            return None, 0, []
        title = title if isinstance(title, str) else ""
        duration = duration if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None
        hs = set(hashtags(title)) | {str(t).lower().replace(" ", "") for t in (tags if isinstance(tags, (list, tuple, set)) else []) if t}
        nt = _norm(title)
        hit = {h: self.us[h] for h in hs if h in self.us}
        for key, name in self.ipk.items():
            if name in self.us_ip and key in nt:
                hit[name] = max(hit.get(name, 0), self.us_ip[name])
        for name, w in self.us_ip.items():
            if name in hs:
                hit[name] = max(hit.get(name, 0), w)
        if not hit:
            return 0.0, 0, []
        ws = sorted(hit.values(), reverse=True)[:4]
        content = min(1.8, sum(w * (1 if i == 0 else 0.5) for i, w in enumerate(ws)))
        d = 0.0
        if duration and self.us_med:
            r = duration / self.us_med
            d = 0.7 if 0.6 <= r <= 1.6 else 0.35 if 0.35 <= r <= 3 else 0.0
        s = round(min(3.0, content + d), 1)
        lv = 3 if s >= 2.2 else 2 if s >= 1.5 else 1 if s >= 0.8 else 0
        return s, lv, [k.lstrip("#") for k in sorted(hit, key=lambda k: -hit[k])[:3]]

    def score(self, platform, title="", tags=None, author=None, duration=None, genre=None):
        """→ (점수 0~3 · 소수 1자리, ★ 0~3, 맞은 것 몇 개)
        genre = 애니 · 게임 채널/영상(at_videos.anime_game · 아는 곳만) — 우리 분야 IP 와 같이 맞으면 ★2 이상(12/16)"""
        if not self.tags:
            return None, 0, []
        title = title if isinstance(title, str) else ""
        duration = duration if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None
        hs = set(hashtags(title))
        for t in (tags if isinstance(tags, (list, tuple, set)) else []):  # 12/16: '#shorts #마인크래프트' 처럼 한 칸에 여러 개면 나눠 읽음
            for part in re.split(r"[#,]", str(t or "")):
                part = part.strip().lower().replace(" ", "")
                if part:
                    hs.add(part)
        nt = _norm(title)
        hit = {}
        for h in hs:
            w = self.tags.get(h)
            if w:
                hit[h] = w
        for key, name in self.ip.items():
            if name not in hit and len(key) >= 5 and key in nt and name in self.tags:
                hit[name] = self.tags[name]
        low = " " + re.sub(r"[^0-9a-z가-힣]+", " ", (title or "").lower()) + " "
        core = set()
        for canon, pats in CORE_IP.items():  # 우리 분야 IP(12/16 사용자: 마인크래프트 · 로블록스 · 프레디 · 파피 · 오징어게임 · 케데헌 · GTA · 댄디 · 99밤)
            if canon in hs or any(a in hs for a in pats["tags"]) or (genre and any(re.search(rx, low) for rx in pats["title"])):  # 제목 낱말만으로는 애니 · 게임 영상일 때만
                core.add(canon)
                w = max(self.tags.get(canon, 0), CORE_W if genre else 0)  # 무게가 없는 IP 는 애니 · 게임 영상일 때만 기본 무게
                if canon not in hit and w:
                    hit[canon] = w
        ws = sorted(hit.values(), reverse=True)[:4]
        content = min(1.6, sum(w * (1 if i == 0 else 0.5) for i, w in enumerate(ws)))
        d = 0.0
        if duration:
            if self.dur["lo"] <= duration <= self.dur["hi"]:
                d = 0.5
            elif 8 <= duration <= 60:
                d = 0.25
        a = 0.0
        au = (author or "").lower()
        if au:
            if platform == "tiktok" and not au.startswith("@"):
                au = "@" + au
            a = max(self.acc.get(platform, {}).get(au, 0), self.voted.get(f"{platform}:{au}", 0), self.learned.get(f"{platform}:{au}", 0))
        s = round(min(3.0, content + d + a), 1)
        if core and genre and (duration is None or duration <= 180):  # 우리 분야 IP + 애니 · 게임 영상(쇼츠 길이) = ★2 이상(문턱은 그대로 · 12/16)
            s = max(s, 1.5)
        star = 3 if s >= 2.2 else 2 if s >= 1.5 else 1 if s >= 0.8 else 0
        return s, star, sorted(hit, key=lambda k: -hit[k])[:3]


def main():
    conn = sqlite3.connect(DB, timeout=60)
    prof = build_profile(conn)
    save_profile(prof)
    print(json.dumps({"tags": len(prof["tags"]), "top": list(prof["tags"])[:15], "duration": prof["duration"], "sources": prof["sources"],
                      "our_style": prof["our_style"]["tags"][:10], "our_dur": prof["our_style"]["duration_med"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
