"""비슷한 채널 '추천 후보' — 여러 세션이 만든 후보 파일을 모아 점수 매기기(12/8 · 총괄 · 사용자 지시 · 자료 약속 루트 `자료형식_후보채널.md`)

흐름: 출처(각 세션 · 계정 추적 자신) → market_ext/candidates/<출처>_YYYY-MM-DD.json
      → build(): 합치기 · 빼기(이미 추적 · 사용자가 뺀 곳 · 우리 팀 · 어린이용) · 점수 → report.json `suggest` → 화면 '추천 후보' · 보기 사본
- 자동으로 추적에 넣지 않아요. 화면에서 [추가]를 눌러야 목록에 들어가요([빼기] = 다시 안 보임).
- 계정 추적 자신의 출처(비용 0 · 이미 모은 자료): tracker_mentions(TikTok · IG 캡션 @언급) · tracker_ttwide(TikTok 넓게 모음 작성자 중 ★ · 🎯 맞는 곳)
- YouTube 후보가 이름 · 영상 주소만 있으면 videos.list(50개 1단위 · 하루 RESOLVE_UNITS 단위까지 · 'suggest:videos' 로 따로 셈)로 채널 id 확인.
  search.list 는 여기서 쓰지 않아요.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIR = HERE.parent / "market_ext" / "candidates"
KST = timezone(timedelta(hours=9))
FILE_RE = re.compile(r"([a-z][a-z0-9_]{2,40})_(\d{4}-\d{2}-\d{2})\.json")
KEEP_DAYS = 7          # 출처마다 가장 최근 파일 하나 · 7일 넘은 파일은 안 읽음
MAX_FILE = 3_000_000
MAX_ITEMS = 500        # 파일 하나에서 읽는 줄 수
ACCUM = {"tracker_search"}  # 출처마다 최신 파일 하나 대신 7일 치를 다 읽는 출처
SHOW = {"youtube": 35, "tiktok": 15, "instagram": 15}  # 화면 · 사본에 싣는 플랫폼별 후보 수(총괄 12/8 · 처음엔 위 30~50곳만)
RESOLVE_UNITS = 10     # YouTube 영상 → 채널 id · 제목(★ · 🎯 재료) 확인(videos.list) 하루 상한(단위 · 50개 1단위)
PLATS = ("youtube", "tiktok", "instagram")
NAME_RE = re.compile(r"(?=[a-z0-9._]*[a-z0-9])[a-z0-9._]{1,30}")  # 점 · 밑줄뿐인 이름은 안 받음
UC_RE = re.compile(r"UC[0-9A-Za-z_-]{22}")
VID_RE = re.compile(r"(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([0-9A-Za-z_-]{11})")
OK_HOST = re.compile(r"https://(?:www\.|m\.)?(?:youtube\.com|youtu\.be|tiktok\.com|instagram\.com)/[^\s\"'<>]{1,280}")
CTRL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")
MENTION_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@([A-Za-z0-9._]{2,30})(?![A-Za-z0-9._]*\.[a-z]{2,}\b)")  # 이메일(이름@mail.ru) 빼기
SRC_LABEL = {"keyword_trends": "대시보드 순위 단골", "keyword_ip": "뜨는 IP 영상", "monthly_top100": "월별 TOP 100 단골",
             "tracker_mentions": "추적 계정이 @언급", "tracker_sound": "같은 소리", "tracker_tags": "같은 태그",
             "tracker_sections": "YouTube 추천 채널 칸", "tracker_search": "취향 검색", "tracker_ttwide": "TikTok 넓게 모음 취향",
             "tracker_igmention": "IG @언급 확인", "tracker_miss": "대시보드 순위 · 우리 분야인데 놓침",
             "recall": "놓친 큰 영상(바깥 순위)", "tracker_likes": "팀 YouTube 좋아요 2개↑ · 우리 분야",
             "tracker_similar": "우리 취향 비슷한 영상 2개↑"}
RECALL_DIR = HERE.parent / "ops_check" / "기록"   # 총괄 recall_날짜.json · auto.missing = 바깥 큰 영상 중 우리 자료에 없는 것(12/14)
RECALL_VID = re.compile(r"[0-9A-Za-z_-]{11}")
RULE = ("여러 세션 출처(market_ext/candidates · 최근 7일 · 출처마다 최신 파일) → 같은 채널끼리 합침 · 이미 추적 · 사용자가 뺀 곳 · 우리 팀 · 어린이용 제외 · "
        "점수 = 출처 수×2 + 근거 횟수×0.4(최대 10) + ★ 평균×1.5 + 🎯 평균×2 + log(최고 조회수)×0.3 + 우리 분야 6(아님 −4) + 놓친 큰 영상이면 log(그 영상 조회수)×0.8 · 어린이용 제외 · 위 YouTube 35 · TikTok 15 · Instagram 15곳만(출처 2곳 이상 겹친 후보 먼저 · 한 출처뿐인 후보는 그 출처당 절반까지) · 자동으로 넣지 않음([추가]를 눌러야)")


LAST = {}


def now():
    return datetime.now(KST)


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS suggest_state (platform TEXT, id TEXT, state TEXT, at TEXT, note TEXT, PRIMARY KEY (platform, id));
    CREATE TABLE IF NOT EXISTS suggest_vid (video_id TEXT PRIMARY KEY, channel_id TEXT, channel_title TEXT, title TEXT, tags TEXT,
        mfk INTEGER, at TEXT);
    """)


def _txt(v, n):
    return CTRL.sub("", v if isinstance(v, str) else "").strip()[:n]


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**12 else 0


def _handle(*vals):
    for v in vals:
        if not isinstance(v, str):
            continue
        v = v.strip()
        m = re.search(r"(?:tiktok\.com/@|instagram\.com/)([A-Za-z0-9._]{1,30})", v)
        h = (m.group(1) if m else v.lstrip("@")).lower().rstrip("/")
        if NAME_RE.fullmatch(h) and h not in ("p", "reel", "reels", "explore", "stories"):
            return h
    return None


def canon_url(platform, key):
    if platform == "youtube":
        return f"https://www.youtube.com/channel/{key}"
    if platform == "tiktok":
        return f"https://www.tiktok.com/@{key}"
    return f"https://www.instagram.com/{key}/"


# ───────────────────────── 파일 읽기 ─────────────────────────
def read_files(today=None):
    """출처마다 가장 최근 파일(KEEP_DAYS 안) → [(source, day, items[])] · 이상한 줄은 버림"""
    today = today or now().date()
    best = {}
    if not DIR.is_dir():
        return []
    for f in DIR.glob("*.json"):
        m = FILE_RE.fullmatch(f.name)
        if not m or not f.is_file():
            continue
        try:
            d = datetime.strptime(m.group(2), "%Y-%m-%d").date()
        except ValueError:
            continue
        if not (0 <= (today - d).days <= KEEP_DAYS):
            continue
        src = m.group(1)
        if src in ACCUM:  # 날마다 다른 검색이라 7일 치를 다 읽음
            best[f"{src}#{d}"] = (d, f)
        elif src not in best or best[src][0] < d:
            best[src] = (d, f)
    out = []
    for src, (d, f) in sorted(best.items()):
        src = src.split("#")[0]
        try:
            if f.stat().st_size > MAX_FILE:
                continue
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = j.get("items") if isinstance(j, dict) else None
        if not isinstance(items, list):
            continue
        out.append((src, d.isoformat(), [x for x in (_clean(i) for i in items[:MAX_ITEMS]) if x]))
    return out


def _clean(i):
    """후보 한 줄 → {platform, id?, vids[], name, handle, reason, evidence[], field, kids} 또는 None"""
    if not isinstance(i, dict):
        return None
    p = i.get("platform")
    if p not in PLATS:
        return None
    ev = []
    for e in (i.get("evidence") if isinstance(i.get("evidence"), list) else [])[:10]:
        if not isinstance(e, dict):
            continue
        vu = e.get("video_url") if isinstance(e.get("video_url"), str) and OK_HOST.fullmatch(e.get("video_url") or "") else None
        ev.append({"type": _txt(e.get("type"), 16), "from": _txt(e.get("from"), 80), "count": min(_int(e.get("count")) or 1, 999), "video_url": vu,
                   "views": _int(e.get("views")) if isinstance(e.get("views"), int) and e.get("views") > 0 else None})
    x = {"platform": p, "name": _txt(i.get("name"), 80), "handle": _txt(i.get("handle"), 40), "reason": _txt(i.get("reason"), 200),
         "evidence": ev, "field": i.get("field") if isinstance(i.get("field"), bool) else None, "kids": i.get("kids") is True}
    if p == "youtube":
        cid = i.get("id") if isinstance(i.get("id"), str) and UC_RE.fullmatch(i.get("id")) else None
        if not cid and isinstance(i.get("url"), str):
            m = UC_RE.search(i["url"])
            cid = m.group(0) if m else None
        x["id"] = cid
        x["vids"] = list(dict.fromkeys(m.group(1) for m in (VID_RE.search(e["video_url"] or "") for e in ev) if m))[:5]
    else:
        x["id"] = _handle(i.get("id"), i.get("handle"), i.get("url"))
        x["vids"] = []
    if not x["id"] and not x["vids"]:
        return None
    if not x["name"] and not x["id"]:
        return None
    return x


def write_source(source, items, day=None, label=None):
    """계정 추적 자신의 출처 파일(같은 형식 · 같은 날은 덮어씀) · label = 파일 안 source 칸(파일 이름과 다를 때 · 예: recall 파일의 'recall_miss')"""
    day = day or now().strftime("%Y-%m-%d")
    DIR.mkdir(parents=True, exist_ok=True)
    f = DIR / f"{source}_{day}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"source": label or source, "made_at": now().isoformat(timespec="seconds"), "items": items}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(f)
    return f


# ───────────────────────── 계정 추적 자신의 출처(비용 0) ─────────────────────────
def own_sources(conn, out, tracked):
    """tracker_mentions · tracker_ttwide 파일 만들기 → 만든 줄 수 {source: n}"""
    import taste
    made = {}
    # ① 캡션 @언급: 추적 · 학습 중인 TikTok · IG 계정 캡션에 나온 남의 계정(두 계정 이상이 언급)
    for plat, q in (("tiktok", "SELECT v.handle, v.title, v.url FROM tt_videos v JOIN tt_accounts a ON a.handle=v.handle WHERE a.active=1 AND a.own=0"),
                    ("instagram", "SELECT m.handle, m.caption, m.url FROM ig_media m JOIN ig_accounts a ON a.handle=m.handle WHERE a.active=1 AND a.own=0")):
        by, cnt, vid = {}, {}, {}
        try:
            rows = conn.execute(q).fetchall()
        except Exception:
            rows = []
        for h, t, u in rows:
            me = (h or "").lstrip("@").lower()
            for m in set(MENTION_RE.findall(t or "")):
                k = m.lower().strip(".")
                if not NAME_RE.fullmatch(k) or k == me or taste._brand(k) or len(k) < 3:
                    continue
                by.setdefault(k, set()).add(me)
                cnt[k] = cnt.get(k, 0) + 1
                vid.setdefault(k, u)
        items = []
        for k, s in sorted(by.items(), key=lambda kv: (-len(kv[1]), -cnt[kv[0]])):
            if (plat, k) in tracked or len(s) < 2:  # 한 계정만 언급한 이름은 캐릭터 · 친구 이름이 많아서 뺌
                continue
            fr = sorted(s)[:3]
            items.append({"platform": plat, "id": k, "handle": "@" + k, "name": "@" + k, "url": canon_url(plat, k),
                          "reason": f"추적 계정 {len(s)}곳이 캡션에서 @{k} 를 {cnt[k]}번 언급",
                          "evidence": [{"type": "mention", "from": "@" + f, "count": 1, "video_url": vid.get(k) if OK_HOST.fullmatch(vid.get(k) or "") else None} for f in fr],
                          "field": None, "kids": False})
            if len(items) >= 80:
                break
        made[f"mentions_{plat}"] = items
    try:
        write_source("tracker_mentions", made.pop("mentions_tiktok") + made.pop("mentions_instagram"))
    except Exception:
        pass
    # ② TikTok 넓게 모음 작성자 중 우리 취향(★ 평균 1.5 이상 또는 🎯2 이상 영상) · 아직 추적 안 함
    agg = {}
    for rows in (((out.get("wide") or {}).get("data") or {}).get("tiktok") or {}).values():
        for r in rows:
            au = str(r.get("author") or "").lstrip("@").lower()
            if not NAME_RE.fullmatch(au) or ("tiktok", au) in tracked:
                continue
            a = agg.setdefault(au, {"n": 0, "st": 0, "lv2": 0, "views": 0, "tags": {}, "url": None})
            a["n"] += 1
            a["st"] += r.get("stars") or 0
            a["lv2"] += 1 if (r.get("like_us_lv") or 0) >= 2 else 0
            a["views"] = max(a["views"], _int(r.get("views")))
            for t in r.get("taste_hit") or []:
                a["tags"][t] = a["tags"].get(t, 0) + 1
            if not a["url"] and OK_HOST.fullmatch(r.get("url") or ""):
                a["url"] = r["url"]
    items = []
    for au, a in sorted(agg.items(), key=lambda kv: -(kv[1]["st"] / kv[1]["n"] + kv[1]["lv2"])):
        avg = a["st"] / a["n"]
        if not (a["n"] >= 2 and (avg >= 1.5 or a["lv2"] >= 1)):
            continue
        top = sorted(a["tags"], key=lambda t: -a["tags"][t])[:3]
        items.append({"platform": "tiktok", "id": au, "handle": "@" + au, "name": "@" + au, "url": canon_url("tiktok", au),
                      "reason": f"TikTok 넓게 모음 영상 {a['n']}개 · ★ 평균 {avg:.1f}" + (f" · 🎯 {a['lv2']}개" if a["lv2"] else "")
                                + (" · #" + " #".join(top) if top else ""),
                      "evidence": [{"type": "tag", "from": "#" + t, "count": a["tags"][t], "video_url": a["url"]} for t in top]
                                  or [{"type": "tag", "from": "넓게 모음", "count": a["n"], "video_url": a["url"]}],
                      "field": True, "kids": False})  # 우리 취향 태그가 맞은 영상들이라 우리 분야로 봄
        if len(items) >= 60:
            break
    try:
        write_source("tracker_ttwide", items)
    except Exception:
        pass
    n_rc = 0
    try:  # ③ 놓친 큰 영상(12/14 · 총괄 · recall_miss): 총괄 recall 기록의 바깥 큰 영상 → 그 채널을 후보로(채널 id 는 resolve 가 영상으로 확인)
        rc = recall_items(conn, tracked)
        write_source("recall", rc, label="recall_miss")
        n_rc = len(rc)
    except Exception:
        pass
    n_lk = 0
    try:  # ④ 팀 YouTube 좋아요 · 저장(yt_saved · 12/15 · 총괄 진행): 좋아요 2개↑ · 추적 안 함 · 제목이 우리 분야 → 후보로만(저절로 안 넣음)
        lk = likes_items(conn)
        write_source("tracker_likes", lk)
        n_lk = len(lk)
    except Exception:
        pass
    return {"tracker_ttwide": len(items), "recall": n_rc, "tracker_likes": n_lk}


LIKE_GENERIC = {"love", "cute", "halloween", "christmas", "funny", "shorts", "edit", "viral", "music", "song"}


def likes_items(conn, min_likes=2):
    """yt_saved 의 바깥 채널(추적 안 함 · 좋아요 · 영상 목록 2개 이상) 중 제목에 우리 분야 말(취향 지문 위 태그 · IP)이 있거나 ★1 이상인 곳"""
    import taste
    import yt_saved
    if not _has(conn, "yt_saved"):
        return []
    tk = yt_saved.tracked_keys(conn)
    prof = taste.load_profile()
    sc = taste.Scorer(prof)
    words = {t for t in list(prof.get("tags") or [])[:60] if len(t) >= 4} | set(taste.IP_TEXT) | {"animation", "animated", "anime", "roblox",
                                                                                                    "minecraft", "cartoon", "meme", "로블록스", "애니", "마인크래프트"}
    words -= LIKE_GENERIC
    by = {}
    for vid, ch, cn, t in conn.execute("SELECT video_id, channel, channel_name, title FROM yt_saved WHERE own=0 AND list NOT LIKE '음악:%' AND channel != ''"):
        k = ch if ch.startswith("UC") else ch.lower()
        if k not in tk:
            by.setdefault(k, []).append((vid, cn or "", t or ""))
    items = []
    for k, v in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(v) < min_likes:
            continue
        low = [t.lower() for _, _, t in v]
        hit = sorted({w for w in words if any(w in x or w in x.replace(" ", "") for x in low)})
        st = max((sc.score("youtube", t, None, None, None)[1] or 0) for _, _, t in v)
        if not hit and st < 1:
            continue
        x = {"platform": "youtube", "name": _txt(v[0][1] or k, 80), "handle": k if k.startswith("@") else "",
             "reason": f"팀 YouTube 계정이 좋아요 · 저장 {len(v)}개" + (" · " + " · ".join("#" + w for w in hit[:3]) if hit else "") + (f" · ★{st}" if st else ""),
             "evidence": [{"type": "like", "from": "팀 YouTube 좋아요", "count": len(v) if i == 0 else 1, "video_url": f"https://www.youtube.com/watch?v={vid}"}
                          for i, (vid, _, _) in enumerate(v[:3])],
             "field": True, "kids": False}
        if k.startswith("UC"):
            x["id"] = k
        items.append(x)
        if len(items) >= 60:
            break
    return items


def recall_missing(days=KEEP_DAYS):
    """총괄 ops_check/기록/recall_*.json(최근 days 일) auto.missing 의 YouTube 영상 → {영상 id: {views, posted, src}} · 조회수 큰 값"""
    out = {}
    if not RECALL_DIR.is_dir():
        return out
    cut = (now() - timedelta(days=days)).strftime("%Y-%m-%d")
    for f in sorted(RECALL_DIR.glob("recall_*.json")):
        m = re.fullmatch(r"recall_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if not m or m.group(1) < cut:
            continue
        try:
            if f.stat().st_size > MAX_FILE:
                continue
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for x in ((d.get("auto") or {}).get("missing") or []) if isinstance(d, dict) else []:
            if not isinstance(x, dict) or "youtube" not in str(x.get("src") or "youtube"):
                continue
            vid = str(x.get("id") or "")
            v = _int(x.get("views")) or 0
            if RECALL_VID.fullmatch(vid) and (vid not in out or v > out[vid]["views"]):
                out[vid] = {"views": v, "posted": _txt(x.get("posted"), 10), "src": _txt(x.get("src"), 40)}
    return out


def recall_missing_tt(days=KEEP_DAYS):
    """총괄 recall 기록 other_platforms.tiktok.missing_ids(최근 days 일) → [영상 번호]"""
    out = []
    if not RECALL_DIR.is_dir():
        return out
    cut = (now() - timedelta(days=days)).strftime("%Y-%m-%d")
    for f in sorted(RECALL_DIR.glob("recall_*.json"), reverse=True):
        m = re.fullmatch(r"recall_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if not m or m.group(1) < cut:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8")) if f.stat().st_size <= MAX_FILE else {}
        except (OSError, ValueError):
            continue
        tt = ((d.get("other_platforms") or {}).get("tiktok") or {}) if isinstance(d, dict) else {}
        for v in (tt.get("missing_ids") or []) + (tt.get("view_missing") or []):
            v = str(v.get("id") if isinstance(v, dict) else v)
            if re.fullmatch(r"\d{8,25}", v) and v not in out:
                out.append(v)
    return out


def recall_items(conn, tracked):
    """놓친 큰 영상 → 후보 줄(자료형식_후보채널.md 형식 · source 'recall_miss') · 채널 id 를 알면 id · 모르면 영상 주소만(resolve 가 확인)"""
    vmap = {r[0]: (r[1], r[2], r[3]) for r in conn.execute("SELECT video_id, channel_id, channel_title, mfk FROM suggest_vid")}
    miss = recall_missing()
    try:  # 전체 기간 받기(alltime.recall_pull)가 이미 읽은 영상이면 채널 id · 이름 · 조회수를 거기서(추가 호출 0)
        import alltime
        miss.update({v: {"views": 0, "posted": "", "src": "사용자 지적"} for v in alltime.RECALL_EXTRA if v not in miss})
        q = ",".join("?" * len(miss))
        for vid, cid, ch, vw in conn.execute(f"SELECT video_id, channel_id, channel, views FROM at_videos WHERE platform='youtube' AND video_id IN ({q})", list(miss)) if miss else []:
            if cid and vid not in vmap:
                vmap[vid] = (cid, ch, None)
            miss[vid]["views"] = max(miss[vid]["views"] or 0, vw or 0)
    except Exception:
        pass
    by = {}
    for vid, x in sorted(miss.items(), key=lambda kv: -kv[1]["views"]):
        cid, title, mfk = vmap.get(vid, (None, None, None))
        if mfk or (cid and ("youtube", cid) in tracked):
            continue
        k = cid or "v:" + vid
        b = by.setdefault(k, {"cid": cid, "name": title or "", "ev": [], "views": 0})
        b["views"] = max(b["views"], x["views"])
        b["ev"].append({"type": "recall", "from": x["src"] or "바깥 순위", "count": 1, "views": x["views"] or None,
                        "video_url": f"https://www.youtube.com/watch?v={vid}"})
    try:  # TikTok 놓친 큰 영상(12/14 · alltime.recall_pull_tt 가 yt-dlp 로 읽어 at_videos 에 넣은 것) → 작성자를 후보로
        tv = recall_missing_tt()
        q = ",".join("?" * len(tv))
        for vid, au, vw in conn.execute(f"SELECT video_id, channel_id, views FROM at_videos WHERE platform='tiktok' AND video_id IN ({q})", tv) if tv else []:
            au = (au or "").lower()
            if not NAME_RE.fullmatch(au) or ("tiktok", au) in tracked:
                continue
            b = by.setdefault("t:" + au, {"cid": au, "name": "@" + au, "ev": [], "views": 0, "plat": "tiktok"})
            b["views"] = max(b["views"], vw or 0)
            b["ev"].append({"type": "recall", "from": "바깥 순위(TikTok)", "count": 1, "views": vw or None,
                            "video_url": f"https://www.tiktok.com/@{au}/video/{vid}"})
    except Exception:
        pass
    items = []
    for k, b in sorted(by.items(), key=lambda kv: -kv[1]["views"]):
        eok = "억" if b["views"] >= 1e8 else "만"
        nv = f"{b['views'] / 1e8:.2f}억" if eok == "억" else f"{b['views'] / 1e4:,.0f}만"
        pl = b.get("plat") or "youtube"
        items.append({"platform": pl, "id": b["cid"], "name": b["name"], "handle": b["name"] if pl == "tiktok" else None,
                      "url": canon_url(pl, b["cid"]) if b["cid"] else b["ev"][0]["video_url"],
                      "reason": f"바깥 순위의 큰 영상(조회 {nv})인데 추적 · 전체 기간 TOP 에 없던 채널", "evidence": b["ev"][:5],
                      "field": None, "kids": False})
    return items[:100]


# ───────────────────────── YouTube 채널 id 확인 ─────────────────────────
def need_vids(conn):
    ensure(conn)
    known = {r[0] for r in conn.execute("SELECT video_id FROM suggest_vid")}
    need, later = [], []  # ① id 모르는 후보 먼저 ② id 는 알지만 ★ · 🎯 잴 영상 제목이 없는 후보(대표 영상 1개)
    for _src, _d, items in read_files():
        for x in items:
            if x["platform"] == "youtube" and not x["kids"]:
                (later if x["id"] else need).extend(v for v in x["vids"][:1] if v not in known)
    return list(dict.fromkeys(need + later))


def resolve(conn, log=lambda s: None):
    """이름만 아는 YouTube 후보 → 채널 id (videos.list snippet+status · 50개 1단위 · 하루 RESOLVE_UNITS 까지) · 반환 확인한 영상 수"""
    from yt import YT, pt_date
    need = need_vids(conn)
    if not need:
        return 0
    used = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method='suggest:videos'", (pt_date(),)).fetchone()[0]
    yt = YT(conn, bucket="suggest")
    got = 0
    for i in range(0, len(need), 50):
        if used + 1 > RESOLVE_UNITS:
            break
        batch = need[i:i + 50]
        data = yt.get("videos", {"part": "snippet,status", "id": ",".join(batch)})
        used += 1
        ts = now().isoformat(timespec="seconds")
        seen = set()
        for it in data.get("items", []):
            sn, st = it.get("snippet") or {}, it.get("status") or {}
            seen.add(it.get("id"))
            conn.execute("INSERT OR REPLACE INTO suggest_vid VALUES (?,?,?,?,?,?,?)",
                         (it.get("id"), sn.get("channelId"), _txt(sn.get("channelTitle"), 80), _txt(sn.get("title"), 200),
                          json.dumps([_txt(t, 40) for t in (sn.get("tags") or [])[:20]], ensure_ascii=False),
                          int(bool(st["madeForKids"])) if "madeForKids" in st else None, ts))
            got += 1
        for v in batch:  # 지워진 영상 등은 빈 줄로 남겨 다시 안 물음
            if v not in seen:
                conn.execute("INSERT OR REPLACE INTO suggest_vid (video_id, at) VALUES (?,?)", (v, ts))
        conn.commit()
    if yt.run_units:
        try:
            yt.write_log("(추천 후보 채널 확인)")
        except Exception:
            pass
    log(f"  · 추천 후보 YouTube 채널 확인 {got}개")
    return got


# ───────────────────────── 합치기 · 점수 ─────────────────────────
def tracked_keys(conn, chans):
    """이미 추적 · 사용자가 뺀 곳 · 우리 팀 → {(platform, key)}, 뺀 곳 {(platform, key)}"""
    import taste
    tr, gone = set(), set()
    q = [("youtube", "SELECT channel_id, active, own, entry FROM channels"),
         ("tiktok", "SELECT handle, active, own, entry FROM tt_accounts"),
         ("instagram", "SELECT handle, active, own, entry FROM ig_accounts")]
    for p, sql in q:
        try:
            for k, active, own, entry in conn.execute(sql):
                k = (k or "") if p == "youtube" else (k or "").lstrip("@").lower()
                if active or own:
                    tr.add((p, k))
                elif not (entry or "").startswith("auto:"):
                    gone.add((p, k))  # 사람이 목록에서 뺀 곳
        except Exception:
            pass
    try:
        for (cid,) in conn.execute("SELECT channel_id FROM auto_recs WHERE state IN ('on','removed','kids')"):
            tr.add(("youtube", cid))
    except Exception:
        pass
    for c in chans:
        p = c.get("platform") or "youtube"
        if p in PLATS:
            tr.add((p, c.get("id") if p == "youtube" else str(c.get("handle") or "").lstrip("@").lower()))
    tr |= {("tiktok", h.lstrip("@").lower()) for h in taste.OWN_TT} | {("instagram", h.lower()) for h in taste.OWN_IG}
    return tr, gone


_VID_RE = re.compile(r"(?:watch\?v=|/shorts/|youtu\.be/)([\w-]{11})|/video/(\d{8,25})|/(?:reel|reels|p|tv)/([\w-]{5,40})")


def _vid_of(u):
    m = _VID_RE.search(u or "")
    return next((g for g in m.groups() if g), None) if m else None


def build(conn, out, chans, scorer=None):
    """report.json `suggest` — 화면 '추천 후보' · 보기 사본 · 대시보드 '찾아온 후보'"""
    import discover
    ensure(conn)
    tracked, gone = tracked_keys(conn, chans)
    try:
        own_sources(conn, out, tracked | gone)
    except Exception:
        pass
    files = read_files()
    vmap = {r[0]: r[1:] for r in conn.execute("SELECT video_id, channel_id, channel_title, title, tags, mfk FROM suggest_vid")}
    by_ch = {}  # 채널 id → 받아 둔 영상(대표 영상 · 검색 결과 등 · ★ · 🎯 재료)
    for v, row in vmap.items():
        if row[0] and row[2]:
            by_ch.setdefault(row[0], []).append(v)
    state = {(r[0], r[1]): (r[2], r[3]) for r in conn.execute("SELECT platform, id, state, at FROM suggest_state")}
    M, wait = {}, 0
    for src, day, items in files:
        for x in items:
            key = x["id"]
            if x["platform"] == "youtube" and not key:
                for v in x["vids"]:
                    if vmap.get(v) and vmap[v][0]:
                        key = vmap[v][0]
                        x["name"] = x["name"] or vmap[v][1] or ""
                        break
            if not key:
                wait += 1
                continue
            if x["platform"] == "youtube":
                x["vids"] = x["vids"] + by_ch.get(key, [])[:3]
            k = (x["platform"], key)
            m = M.setdefault(k, {"platform": x["platform"], "id": key, "name": "", "handle": "", "sources": {}, "evidence": [],
                                 "field": None, "kids": False, "vids": [], "day": day})
            m["name"] = m["name"] or x["name"]
            m["handle"] = m["handle"] or x["handle"]
            m["sources"].setdefault(src, x["reason"])
            m["evidence"] += [dict(e, src=src) for e in x["evidence"]]
            m["vids"] += x["vids"]
            m["field"] = True if x["field"] is True or m["field"] is True else (False if x["field"] is False else m["field"])
            m["kids"] = m["kids"] or x["kids"]
            m["day"] = min(m["day"], day)
    try:  # 광고 추정 영상이 근거면 그 근거는 버리고, 근거가 광고뿐인 후보는 만들지 않음(12/16 · 사용자 지시 · adflag.py)
        import adflag
        ads = adflag.applied(conn)
    except Exception:
        adflag, ads = None, set()
    if ads:
        for k in list(M):
            m = M[k]
            p = m["platform"]
            refs = [(e, _vid_of(e.get("video_url"))) for e in m["evidence"]]
            bad = [e for e, v in refs if v and (p, v) in ads]
            vbad = [v for v in m["vids"] if (p, v) in ads]
            if not bad and not vbad:
                continue
            m["evidence"] = [e for e in m["evidence"] if e not in bad]
            m["vids"] = [v for v in m["vids"] if (p, v) not in ads]
            if not m["evidence"] and not m["vids"]:
                del M[k]
                adflag.note("suggest", 1)
    # 별 · 🎯 · 조회수 재료: 넓게 모음 · 이번 달 줄(작성자 · 채널 id) + YouTube 확인한 영상 제목
    rows_by = {}
    for blk in ("wide", "monthly", "similar"):  # similar = ③ 비슷한 추천 풀(12/16)
        for p, months in (((out.get(blk) or {}).get("data")) or {}).items():
            for rows in (months or {}).values():
                for r in rows:
                    au = str(r.get("author") or "").lstrip("@").lower()
                    cid = str(r.get("channel_id") or "")
                    key = au or (cid if p == "youtube" else cid.split(":", 1)[-1].lstrip("@").lower())
                    if key:
                        rows_by.setdefault((p, key), []).append((r.get("stars") or 0, r.get("like_us_lv") or 0, _int(r.get("views")) or _int(r.get("gain"))))
    global LAST  # 분야 놓침률(missrate.py)이 '후보에 있나'를 볼 때 씀 — 후보 키 → 출처들 · 이름(12/8)
    LAST = {k: (set(m["sources"]), (m["name"] or "").lower()) for k, m in M.items()}
    items, n_gone, n_kids, n_dis = [], 0, 0, 0
    for k, m in M.items():
        if k in tracked:
            continue
        if k in gone:
            n_gone += 1
            continue
        st = state.get(k)
        if st and st[0] == "dismissed":
            n_dis += 1
            continue
        texts = [vmap[v][2] for v in m["vids"] if vmap.get(v) and vmap[v][2]]
        kid = "후보 파일에 어린이용 표시" if m["kids"] else None
        if not kid:
            try:
                kid = discover.kids_reason(conn, m["id"], m["name"], texts) if m["platform"] == "youtube" else (
                    f"이름에 유아 낱말" if discover.KIDS_RE.search(m["name"] or "") else None)
            except Exception:
                kid = None
            if not kid and any(vmap.get(v) and vmap[v][4] for v in m["vids"]):
                kid = "YouTube 가 영상을 '아동용(madeForKids)'으로 표시"
        if kid:
            n_kids += 1
            continue
        tr = list(rows_by.get(k, []))
        if scorer and m["platform"] == "youtube":
            for v in dict.fromkeys(m["vids"]):
                if vmap.get(v) and vmap[v][2]:
                    try:
                        tg = json.loads(vmap[v][3] or "[]")
                        _s, stars, _h = scorer.score("youtube", vmap[v][2], tg, m["id"], None)
                        _l, lv, _w = scorer.like_us("youtube", vmap[v][2], tg, None)
                        tr.append((stars or 0, lv or 0, 0))
                    except Exception:
                        pass
        avg_st = sum(t[0] for t in tr) / len(tr) if tr else None
        avg_lv = sum(t[1] for t in tr) / len(tr) if tr else None
        big = max((e.get("views") or 0 for e in m["evidence"] if e.get("src") == "recall"), default=0)  # 놓친 큰 영상 조회수(가중)
        top_v = max(max((t[2] for t in tr), default=0), big)
        n_src = len(m["sources"])
        n_ev = sum(e["count"] for e in m["evidence"])
        sc = 2 * n_src + 0.4 * min(n_ev, 10) + 1.5 * (avg_st or 0) + 2 * (avg_lv or 0) + 0.3 * math.log10(top_v + 1)
        sc += 6 if m["field"] is True else -4 if m["field"] is False else 0  # 우리 분야를 크게 앞에(총괄 12/8)
        sc += 3 if any(e.get("src") == "recall" and e.get("from") == "사용자 지적" for e in m["evidence"]) else 0  # 사용자가 직접 짚은 영상의 채널(12/14 · MYTHRA)
        sc += min(3.0, 0.5 * sum(e["count"] for e in m["evidence"] if e.get("src") == "tracker_likes" and e.get("type") == "like")) if "tracker_likes" in m["sources"] else 0  # 팀 계정이 직접 좋아요한 채널(12/15 · 좋아요 1개 +0.5 · 최대 +3)
        sc += 0.8 * math.log10(big + 1) if big else 0  # 놓친 큰 영상(12/14 · 1억이면 +6.4 · 출처 하나뿐이어도 화면 위 35 안에 들게)
        why = [f"{SRC_LABEL.get(s, s)}: {r}" if r else SRC_LABEL.get(s, s) for s, r in m["sources"].items()][:4]
        if avg_st is not None:
            why.append(f"★ 평균 {avg_st:.1f}" + (f" · 🎯 평균 {avg_lv:.1f}" if avg_lv else "") + f" (영상 {len(tr)}개)")
        if n_src >= 2:
            why.append(f"{n_src}곳 출처에서 같이 나옴")
        ev = sorted(m["evidence"], key=lambda e: -e["count"])[:5]
        items.append({"platform": m["platform"], "id": m["id"], "name": m["name"] or m["handle"] or m["id"], "handle": m["handle"] or None,
                      "url": canon_url(m["platform"], m["id"]), "score": round(sc, 2), "sources": sorted(m["sources"]),
                      "source_labels": [SRC_LABEL.get(s, s) for s in sorted(m["sources"])], "why": why,
                      "evidence": [{"type": e["type"], "from": e["from"], "count": e["count"], "video_url": e["video_url"], "src": e["src"]} for e in ev],
                      "stars_avg": round(avg_st, 2) if avg_st is not None else None, "like_us_avg": round(avg_lv, 2) if avg_lv is not None else None,
                      "n_videos": len(tr), "top_views": top_v or None, "field": m["field"], "first_seen": m["day"],
                      "state": "added" if st and st[0] == "added" else "new", "celeb": _celeb(conn, m["platform"], m["id"])})
    items.sort(key=lambda x: -x["score"])
    by_src = {}
    for src, day, its in files:
        b = by_src.setdefault(src, {"label": SRC_LABEL.get(src, src), "day": day, "n": 0})
        b["n"] += len(its)
        b["day"] = max(b["day"], day)
    shown = []
    for p in PLATS:  # 출처 쏠림 상한(총괄 12/8): 출처 2곳 이상 겹친 후보 먼저(상한 없음) → 한 출처뿐인 후보는 그 출처당 자리의 절반까지
        cap, half, per = SHOW[p], max(1, SHOW[p] // 2), {}
        mine = [y for y in items if y["platform"] == p]
        pick = [y for y in mine if len(y["sources"]) >= 2][:cap]
        for y in mine:
            if len(pick) >= cap:
                break
            if len(y["sources"]) == 1 and per.get(y["sources"][0], 0) < half:
                per[y["sources"][0]] = per.get(y["sources"][0], 0) + 1
                pick.append(y)
        shown += pick
    shown.sort(key=lambda x: -x["score"])
    return {"at": now().isoformat(timespec="seconds"), "rule": RULE, "items": shown, "n_total": len(items),
            "by_platform": {p: sum(1 for x in shown if x["platform"] == p) for p in PLATS},
            "total_by_platform": {p: sum(1 for x in items if x["platform"] == p) for p in PLATS},
            "sources": by_src, "wait_resolve": wait, "excluded": {"gone": n_gone, "kids": n_kids, "dismissed": n_dis}}


def mark_merged(conn):
    """H16 · H18(넘겨주기): 합친 파일 이름 · mtime · 시각 기록 — 남이 만든 파일 + 우리 tracker_* 파일(같은 합치기에서 읽음 ·
    12/8 · 검진이 tracker_* 도 보므로 같이 적음)"""
    ensure(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS suggest_files (name TEXT PRIMARY KEY, mtime REAL, at TEXT)")
    ts = now().isoformat(timespec="seconds")
    files = other_files() + ([f for f in DIR.glob("tracker_*.json") if FILE_RE.fullmatch(f.name) and f.is_file()] if DIR.is_dir() else [])
    for f in files:
        try:
            conn.execute("INSERT OR REPLACE INTO suggest_files VALUES (?,?,?)", (f.name, f.stat().st_mtime, ts))
        except OSError:
            pass
    conn.commit()


def other_files():
    """다른 세션이 만든 후보 파일(우리 tracker_* 빼고)"""
    if not DIR.is_dir():
        return []
    return [f for f in DIR.glob("*.json") if FILE_RE.fullmatch(f.name) and not f.name.startswith("tracker_") and f.is_file()]


def set_state(conn, platform, key, st, note=""):
    ensure(conn)
    conn.execute("INSERT OR REPLACE INTO suggest_state VALUES (?,?,?,?,?)", (platform, key, st, now().isoformat(timespec="seconds"), note[:80]))
    conn.commit()


def valid_key(platform, key):
    if platform == "youtube":
        return isinstance(key, str) and bool(UC_RE.fullmatch(key))
    return platform in PLATS and isinstance(key, str) and bool(NAME_RE.fullmatch(key))


# ───────────────────────── ③ 취향 검색(search.list 하루 1회 · 12/8 · 총괄) ─────────────────────────
SEARCH_PER_DAY = 1   # 하루 5회 상한(yt.SEARCH_DAILY_MAX) 안에서 1회만 · 상한은 늘리지 않음


def search_queries():
    """우리 팀 영상 태그(our_style) · IP 중 남의 영상 취향(tags)에도 있는 것 → '#태그' 순번 목록(팀 고유 이름은 빠짐)"""
    import taste
    p = taste.load_profile() or {}
    tg = p.get("tags") or {}
    us = (p.get("our_style") or {})
    cand = {}
    for t, w in list((us.get("weights") or {}).items()) + list((us.get("ips") or {}).items()):
        t = str(t).lstrip("#").lower()
        if t in tg and re.fullmatch(r"[a-z0-9]{3,30}", t) and not taste._brand(t):
            cand[t] = max(cand.get(t, 0), w * tg[t])
    return [t for t, _ in sorted(cand.items(), key=lambda kv: -kv[1])[:12]]


def search_one(conn, yt, log=lambda s: None):
    """하루(한국 날짜) 한 번 · 순번 태그로 최근 7일 쇼츠 조회수 순 25개 → tracker_search 파일(채널별 · 우리 분야) · 반환 후보 수"""
    ensure(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS suggest_search (date TEXT PRIMARY KEY, q TEXT, n INTEGER, at TEXT)")
    day = now().strftime("%Y-%m-%d")
    if conn.execute("SELECT 1 FROM suggest_search WHERE date=?", (day,)).fetchone():
        return 0
    qs = search_queries()
    if not qs or yt.search_left() <= 0:
        return 0
    q = qs[now().toordinal() % len(qs)]
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT OR REPLACE INTO suggest_search VALUES (?,?,?,?)", (day, q, 0, now().isoformat(timespec="seconds")))
    conn.commit()  # 실패해도 같은 날 다시 안 부름(하루 1회)
    res = yt.get("search", {"part": "snippet", "q": "#" + q, "type": "video", "videoDuration": "short", "order": "viewCount",
                            "publishedAfter": after, "maxResults": "25"}).get("items", [])
    ids = [x["id"]["videoId"] for x in res if isinstance(x.get("id"), dict) and x["id"].get("videoId")]
    by = {}
    if ids:
        vs = yt.get("videos", {"part": "snippet,status,statistics", "id": ",".join(ids)}).get("items", [])
        ts = now().isoformat(timespec="seconds")
        for it in vs:
            sn, st, sx = it.get("snippet") or {}, it.get("status") or {}, it.get("statistics") or {}
            mfk = int(bool(st["madeForKids"])) if "madeForKids" in st else None
            conn.execute("INSERT OR REPLACE INTO suggest_vid VALUES (?,?,?,?,?,?,?)",
                         (it.get("id"), sn.get("channelId"), _txt(sn.get("channelTitle"), 80), _txt(sn.get("title"), 200),
                          json.dumps([_txt(t, 40) for t in (sn.get("tags") or [])[:20]], ensure_ascii=False), mfk, ts))
            cid = sn.get("channelId")
            if not cid or not UC_RE.fullmatch(cid):
                continue
            b = by.setdefault(cid, {"name": _txt(sn.get("channelTitle"), 80), "n": 0, "views": 0, "vid": it.get("id"), "kids": False})
            b["n"] += 1
            v = int(sx.get("viewCount") or 0) if str(sx.get("viewCount") or "0").isdigit() else 0
            if v > b["views"]:
                b["views"], b["vid"] = v, it.get("id")
            b["kids"] = b["kids"] or bool(mfk)
        conn.commit()
    items = [{"platform": "youtube", "id": cid, "handle": "", "name": b["name"], "url": canon_url("youtube", cid),
              "reason": f"취향 태그 #{q} 검색(최근 7일 쇼츠 · 조회수 순)에 {b['n']}개 · 최고 {b['views']:,}회",
              "evidence": [{"type": "search", "from": "#" + q, "count": b["n"], "video_url": f"https://www.youtube.com/watch?v={b['vid']}"}],
              "field": True, "kids": b["kids"]} for cid, b in sorted(by.items(), key=lambda kv: -kv[1]["views"])]
    write_source("tracker_search", items, day)
    conn.execute("UPDATE suggest_search SET n=? WHERE date=?", (len(items), day))
    conn.commit()
    log(f"  · 취향 검색 #{q} → 후보 채널 {len(items)}곳(search.list 1회)")
    return len(items)


# ───────────────────────── ④ YouTube '추천 채널' 칸(channelSections · 채널마다 주 1회 · 12/8 · 총괄) ─────────────────────────
REF_FILE = HERE.parent / "youtube_monthly" / "ref_channels.json"  # 월별 세션 기준 237곳(읽기만 · 월별은 부르지 않기로)
SECTIONS_EVERY = 7       # 같은 채널은 7일에 한 번
SECTIONS_UNITS = 100     # 하루 상한(channelSections 1 + 이름 확인 channels 50개 1) — 약 500곳을 일주일에 나눠 돎


def _seeds(conn):
    """칸을 볼 채널: 월별 기준(팀 · 어린이용 빼고 · 분야 표시) + 추적 · 학습 YouTube(우리 팀 빼고) → {channel_id: (이름, 우리 분야?)}"""
    out = {}
    try:
        d = json.loads(REF_FILE.read_text(encoding="utf-8"))
        for x in d.get("channels") or []:
            if not isinstance(x, dict):
                continue
            cid = x.get("id")
            if isinstance(cid, str) and UC_RE.fullmatch(cid) and not x.get("team") and not x.get("kids") and not x.get("kidsChannel"):
                out[cid] = (_txt(x.get("title"), 80) or cid, x.get("type") in ("roblox", "minecraft", "animation"))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    for cid, title in conn.execute("SELECT channel_id, title FROM channels WHERE active=1 AND own=0"):
        if cid and UC_RE.fullmatch(cid):
            out.setdefault(cid, (_txt(title, 80) or cid, True))  # 사람이 넣은 · 자동 추천 채널 = 우리가 고른 곳
    return out


def sections(conn, log=lambda s: None):
    """오늘 몫(하루 SECTIONS_UNITS 단위 안)만 channelSections 를 불러 '추천 채널' 칸 → tracker_sections 파일(7일 치 칸을 모두 합침) · 반환 새로 본 채널 수"""
    from yt import YT, pt_date
    ensure(conn)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS suggest_sections (channel_id TEXT PRIMARY KEY, checked_at TEXT, links TEXT);
    CREATE TABLE IF NOT EXISTS suggest_chan (channel_id TEXT PRIMARY KEY, title TEXT, handle TEXT, mfk INTEGER, subs INTEGER, at TEXT);
    """)
    seeds = _seeds(conn)
    done = dict(conn.execute("SELECT channel_id, checked_at FROM suggest_sections").fetchall())
    cut = (now() - timedelta(days=SECTIONS_EVERY)).isoformat(timespec="seconds")
    todo = sorted((c for c in seeds if (done.get(c) or "") < cut), key=lambda c: done.get(c) or "")
    used = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method IN ('suggest:channelSections','suggest:channels')",
                        (pt_date(),)).fetchone()[0]
    yt = YT(conn, bucket="suggest")
    n, errs = 0, 0
    for cid in todo:
        if used + 10 > SECTIONS_UNITS:  # 이름 확인(channels 50개 1단위) 몫 10단위 남김
            break
        try:
            data = yt.get("channelSections", {"part": "contentDetails", "channelId": cid})
            errs = 0
        except Exception as e:
            used += 1
            errs += 1
            if errs >= 3:  # 할당량 · 키 문제 같은 전체 실패면 멈춤(기록 안 남겨 다음에 다시)
                log(f"  · 추천 채널 칸 연달아 실패({type(e).__name__}) · 멈춤")
                break
            if not re.search(r"HTTP 404|notFound|not found", str(e), re.I):  # 없는 채널만 '봤음'으로 · 잠깐 문제는 다음에 다시
                continue
            conn.execute("INSERT OR REPLACE INTO suggest_sections VALUES (?,?,?)", (cid, now().isoformat(timespec="seconds"), "[]"))
            conn.commit()
            continue
        used += 1
        links = []
        for sec in data.get("items", []):
            for x in ((sec.get("contentDetails") or {}).get("channels") or [])[:50]:
                if isinstance(x, str) and UC_RE.fullmatch(x) and x != cid:
                    links.append(x)
        conn.execute("INSERT OR REPLACE INTO suggest_sections VALUES (?,?,?)", (cid, now().isoformat(timespec="seconds"), json.dumps(sorted(set(links)))))
        conn.commit()
        n += 1
    # 이름 모르는 채널 → channels.list(50개 1단위 · snippet · status · statistics)
    known = {r[0] for r in conn.execute("SELECT channel_id FROM suggest_chan")}
    allk = set()
    for (lk,) in conn.execute("SELECT links FROM suggest_sections"):
        try:
            allk |= set(json.loads(lk or "[]"))
        except ValueError:
            pass
    need = sorted(allk - known - set(seeds))
    for i in range(0, len(need), 50):
        if used + 1 > SECTIONS_UNITS:
            break
        batch = need[i:i + 50]
        try:
            items = yt.get("channels", {"part": "snippet,status,statistics", "id": ",".join(batch)}).get("items", [])
        except Exception:
            break
        used += 1
        ts = now().isoformat(timespec="seconds")
        got = set()
        for it in items:
            sn, st, sx = it.get("snippet") or {}, it.get("status") or {}, it.get("statistics") or {}
            got.add(it.get("id"))
            subs = int(sx.get("subscriberCount")) if str(sx.get("subscriberCount") or "").isdigit() else None
            conn.execute("INSERT OR REPLACE INTO suggest_chan VALUES (?,?,?,?,?,?)",
                         (it.get("id"), _txt(sn.get("title"), 80), _txt(sn.get("customUrl"), 40),
                          int(bool(st["madeForKids"])) if "madeForKids" in st else None, subs, ts))
        for c in batch:
            if c not in got:
                conn.execute("INSERT OR REPLACE INTO suggest_chan (channel_id, at) VALUES (?,?)", (c, ts))
        conn.commit()
    if yt.run_units:
        try:
            yt.write_log("(추천 후보 · 추천 채널 칸)")
        except Exception:
            pass
    write_sections(conn, seeds)
    log(f"  · 추천 채널 칸 {n}곳 확인 · 오늘 {used}/{SECTIONS_UNITS}단위")
    return n


def write_sections(conn, seeds=None):
    """지금까지 본 칸 전부 → tracker_sections 파일(링크된 채널별 · 몇 곳이 걸었나)"""
    seeds = seeds if seeds is not None else _seeds(conn)
    ch = {r[0]: r[1:] for r in conn.execute("SELECT channel_id, title, handle, mfk, subs FROM suggest_chan")}
    by = {}
    for cid, lk in conn.execute("SELECT channel_id, links FROM suggest_sections"):
        try:
            links = json.loads(lk or "[]")
        except ValueError:
            continue
        for x in links:
            by.setdefault(x, []).append(cid)
    items = []
    for x, frm in sorted(by.items(), key=lambda kv: -len(kv[1])):
        info = ch.get(x)
        if not info or not info[0]:
            continue  # 이름 확인 전 · 지워진 채널
        fn = [seeds.get(f, (f, False)) for f in frm]
        items.append({"platform": "youtube", "id": x, "handle": info[1] or "", "name": info[0], "url": canon_url("youtube", x),
                      "reason": f"채널 {len(frm)}곳이 '추천 채널' 칸에 걸어 둠(" + ", ".join(n for n, _ in fn[:3]) + (" 등" if len(fn) > 3 else "") + ")",
                      "evidence": [{"type": "section", "from": n, "count": 1, "video_url": None} for n, _ in fn[:5]],
                      "field": True if any(f for _, f in fn) else None, "kids": bool(info[2])})
        if len(items) >= 300:
            break
    if items:
        write_source("tracker_sections", items)
    return len(items)


# ───────────────────────── ⑤ Instagram @언급 확인(business_discovery · 하루 약 20회 · 12/8 · 총괄) ─────────────────────────
IG_PER_RUN = 7     # Instagram 수집 1회(하루 3회)마다 · 하루 약 20회 · 시간당 80 한도 안
IG_PER_DAY = 21    # 하루(한국 날짜) 상한 — 수집이 여러 번 돌아도 넘지 않게
IG_RECHECK = 30    # 같은 계정은 30일에 한 번


def _ig_mentioned(conn):
    """추적 IG 계정 캡션 + 넓게 모음(해시태그) 캡션의 @언급 → {handle: (언급 수, 출처 이름들)} — 우리 팀 · 추적 중 · 브랜드 빼고"""
    import taste
    me = {r[0] for r in conn.execute("SELECT handle FROM ig_accounts")} | {h.lower() for h in taste.OWN_IG}
    cnt, frm = {}, {}
    rows = []
    try:
        rows += [("@" + h, t) for h, t in conn.execute(
            "SELECT m.handle, m.caption FROM ig_media m JOIN ig_accounts a ON a.handle=m.handle WHERE a.active=1 AND a.own=0")]
    except Exception:
        pass
    try:
        rows += [("넓게 모음(#해시태그)", t) for (t,) in conn.execute("SELECT caption FROM ig_tag_media WHERE caption LIKE '%@%'")]
    except Exception:
        pass
    for src, t in rows:
        for m in set(MENTION_RE.findall(t or "")):
            k = m.lower().strip(".")
            if not NAME_RE.fullmatch(k) or k in me or taste._brand(k) or len(k) < 3:
                continue
            cnt[k] = cnt.get(k, 0) + 1
            frm.setdefault(k, set()).add(src)
    return {k: (cnt[k], sorted(frm[k])) for k in cnt}


def ig_mentions(conn, log=lambda s: None, limit=IG_PER_RUN):
    """언급 많은 순으로 아직 안 본 계정만 business_discovery → 프로(팔로워 · 최근 캡션 ★) · 개인 → tracker_igmention 파일 · 반환 확인 수"""
    import instagram
    import taste
    ensure(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS suggest_ig (handle TEXT PRIMARY KEY, kind TEXT, name TEXT, followers INTEGER, media INTEGER,
        stars REAL, lv REAL, n INTEGER, checked TEXT, error TEXT)""")
    ment = _ig_mentioned(conn)
    cut = (now() - timedelta(days=IG_RECHECK)).isoformat(timespec="seconds")
    seen = dict(conn.execute("SELECT handle, checked FROM suggest_ig").fetchall())
    today_n = conn.execute("SELECT COUNT(*) FROM suggest_ig WHERE checked LIKE ?", (now().strftime("%Y-%m-%d") + "%",)).fetchone()[0]
    limit = max(0, min(limit, IG_PER_DAY - today_n))
    todo = [h for h, _ in sorted(ment.items(), key=lambda kv: (-len(kv[1][1]), -kv[1][0])) if (seen.get(h) or "") < cut][:limit]
    env = instagram._env()
    n = 0
    if todo and env.get("IG_PAGE_TOKEN") and env.get("IG_USER_ID"):
        try:
            sc = taste.Scorer(taste.load_profile() or {})
        except Exception:
            sc = None
        for h in todo:
            ts = now().isoformat(timespec="seconds")
            try:
                b, usage = instagram.fetch(h)
                caps = [(m.get("caption") or "") for m in ((b.get("media") or {}).get("data") or [])][:12]
                st, lv = [], []
                for cp in caps:
                    if sc:
                        try:
                            st.append(sc.score("instagram", cp, None, h, None)[1] or 0)
                            lv.append(sc.like_us("instagram", cp, None, None)[1] or 0)
                        except Exception:
                            pass
                conn.execute("INSERT OR REPLACE INTO suggest_ig VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                             (h, "pro", _txt(b.get("name"), 80), b.get("followers_count") if isinstance(b.get("followers_count"), int) else None,
                              b.get("media_count") if isinstance(b.get("media_count"), int) else None,
                              round(sum(st) / len(st), 2) if st else None, round(sum(lv) / len(lv), 2) if lv else None, len(st), ts))
                n += 1
                if usage and usage >= 80:
                    conn.commit()
                    log("  · IG 언급 확인: Meta 사용률 80% 넘음 · 다음 회차에")
                    break
            except instagram.NotPro:
                conn.execute("INSERT OR REPLACE INTO suggest_ig (handle, kind, checked) VALUES (?,?,?)", (h, "personal", ts))
                n += 1
            except Exception as e:
                msg = instagram.scrub(e)[:120]
                if "한도" in msg or "열쇠" in msg or instagram.net_fail(msg):
                    log("  · IG 언급 확인 멈춤: " + msg[:60])
                    break
                conn.execute("INSERT OR REPLACE INTO suggest_ig (handle, kind, checked, error) VALUES (?,?,?,?)", (h, "error", ts, msg))
            conn.commit()
    write_igmention(conn, ment)
    if n:
        log(f"  · IG 언급 계정 확인 {n}곳(business_discovery)")
    return n


def write_igmention(conn, ment=None):
    """확인한 언급 계정 → tracker_igmention 파일(프로 = 팔로워 · 캡션 ★ · 개인 = [추가]하면 비서가 읽음)"""
    ment = ment if ment is not None else _ig_mentioned(conn)
    items = []
    for h, kind, name, fol, st, lv, nn in conn.execute(
            "SELECT handle, kind, name, followers, stars, lv, n FROM suggest_ig WHERE kind IN ('pro','personal')"):
        c, frm = ment.get(h, (0, []))
        if not c:
            continue
        why = f"추적 · 넓게 모음 캡션에서 @{h} 를 {c}번 언급(" + ", ".join(frm[:3]) + ")"
        why += (f" · 팔로워 {fol:,}" if fol else "") + (f" · 최근 캡션 ★ 평균 {st:.1f}" if st is not None else "") if kind == "pro" else " · 개인 계정([추가]하면 비서가 부계정으로 읽어요)"
        items.append({"platform": "instagram", "id": h, "handle": "@" + h, "name": name or "@" + h, "url": canon_url("instagram", h), "reason": why,
                      "evidence": [{"type": "mention", "from": f, "count": 1, "video_url": None} for f in frm[:5]],
                      "field": True if (st or 0) >= 1.5 or (lv or 0) >= 1 else None, "kids": False})
    write_source("tracker_igmention", items)
    return len(items)


# ───────────────────────── ② YouTube 7일 시험 추적(기본 꺼짐 · 12/8 · 총괄이 후보 품질을 3일 본 뒤 켬) ─────────────────────────
TRIAL_FLAG = HERE / "suggest_trial.on"   # 이 파일이 있을 때만 돎(없으면 아무것도 안 함 · 세 플랫폼 공통 스위치)
TRIAL_OFF = {p: HERE / f"suggest_trial_{p}.off" for p in PLATS}  # 플랫폼 하나만 끄기(있으면 그 플랫폼은 새로 안 넣음 · 7일 판정은 계속)
TRIAL_PER_DAY = {"youtube": 3, "tiktok": 2, "instagram": 2}  # 하루 몇 곳(총괄 12/8 · 사용자 '자동으로 올려 줘')
TRIAL_PER_DAY_YT = TRIAL_PER_DAY["youtube"]
TRIAL_DAYS = 7
TRIAL_MEMO = "추천 후보 7일 시험"
TRIAL_LABEL = "자동 추가 · 7일 시험"
TT_BLOCK_PAUSE = 3   # 최근 이틀 TikTok 막힘(ratelimit · error) 계정이 이만큼 넘으면 TikTok 새 시험을 쉼
IG_PRO_CHECK = 4     # 하루 business_discovery 로 프로 계정인지 확인하는 수(1곳 1호출 · 시간당 한도 안)


def _trial_rows(c):
    """7일 판정용 (★ 평균 · 🎯2 수 · 영상 수) — 12/21: 광고 추정 빼고 · 자동 학습 몫을 뺀 취향(stars_base)이 있으면 그것으로(autolearn.perf)"""
    import autolearn
    st, lv2, n = autolearn.perf(c)
    return (st if n else None), lv2, n


def _ig_pro(conn, h, log):
    """Instagram 후보가 프로 계정인지(suggest_ig 기록 · 없으면 business_discovery 1호출로 확인) → True | False | None(모름)"""
    r = conn.execute("SELECT kind, checked FROM suggest_ig WHERE handle=?", (h,)).fetchone() if _has(conn, "suggest_ig") else None
    if r and not (r[0] == "error" and str(r[1] or "")[:10] < now().strftime("%Y-%m-%d")):  # 잠깐 오류는 다음 날 다시 확인
        return {"pro": True, "personal": False}.get(r[0])
    import instagram
    ensure_ig(conn)
    ts = now().isoformat(timespec="seconds")
    try:
        b, _u = instagram.fetch(h)
        conn.execute("INSERT OR REPLACE INTO suggest_ig (handle, kind, name, followers, media, checked, bio) VALUES (?,?,?,?,?,?,?)",
                     (h, "pro", _txt(b.get("name"), 80), b.get("followers_count") if isinstance(b.get("followers_count"), int) else None,
                      b.get("media_count") if isinstance(b.get("media_count"), int) else None, ts, _txt(b.get("biography"), 300)))
        return True
    except instagram.NotPro:
        conn.execute("INSERT OR REPLACE INTO suggest_ig (handle, kind, checked) VALUES (?,?,?)", (h, "personal", ts))
        return False
    except Exception as e:
        conn.execute("INSERT OR REPLACE INTO suggest_ig (handle, kind, checked, error) VALUES (?,?,?,?)", (h, "error", ts, type(e).__name__))
        log(f"  · IG 프로 계정 확인 못 함 @{h} ({type(e).__name__})")
        return None
    finally:
        conn.commit()


def _celeb(conn, p, key):
    try:
        import celeb
        return celeb.mark(p, key, conn)
    except Exception:  # noqa: BLE001
        return None


def _has(conn, tbl):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone())


def _tlog(conn, day, p, kind):
    conn.execute("CREATE TABLE IF NOT EXISTS trial_log (date TEXT, platform TEXT, id TEXT, kind TEXT)")
    return conn.execute("SELECT COUNT(*) FROM trial_log WHERE date=? AND platform=? AND kind=?", (day, p, kind)).fetchone()[0]


def ensure_ig(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS suggest_ig (handle TEXT PRIMARY KEY, kind TEXT, name TEXT, followers INTEGER, media INTEGER,
        stars REAL, lv REAL, n INTEGER, checked TEXT, error TEXT)""")
    if "bio" not in {r[1] for r in conn.execute("PRAGMA table_info(suggest_ig)")}:
        conn.execute("ALTER TABLE suggest_ig ADD COLUMN bio TEXT")  # 소개글(같은 호출 · 연예인 거르기용 · 12/21)


def _deactivate(conn, p, key):
    if p == "youtube":
        conn.execute("UPDATE channels SET active=0 WHERE channel_id=?", (key,))
    elif p == "tiktok":
        conn.execute("UPDATE tt_accounts SET active=0 WHERE lower(ltrim(handle,'@'))=?", (key,))
    else:
        conn.execute("UPDATE ig_accounts SET active=0 WHERE lower(handle)=?", (key,))


def _learn_mark(conn, p, key, state, msg):
    """학습 칸(learn_log)에 한 줄 — 대시보드 #learned · 화면 '넣은 채널'에 '자동 추가 · 7일 시험' 으로 보임
    state 'trial' 은 취향 학습(learned())에 안 섞임 · 시험 통과하면 'done' 으로 바꿔 그때부터 학습 몫"""
    try:
        import learnlog
        key_l = key.lower()
        r = conn.execute("SELECT id FROM learn_log WHERE platform=? AND key=? AND state='trial' ORDER BY id DESC LIMIT 1", (p, key_l)).fetchone()
        if state == "trial" or not r:
            if state == "trial":
                learnlog.start(conn, p, canon_url(p, key), key_l, state="trial", msg=msg, via="auto")  # 12/21: 자동 표시
            return
        learnlog.finish(conn, r[0], state, msg)
    except Exception:
        pass


def trial(conn, report, log=lambda s: None):
    """켜져 있으면(suggest_trial.on · 플랫폼별 suggest_trial_<p>.off 로 하나만 끔):
    ① 7일 지난 시험 채널 · 계정 중 취향이 낮은 곳(★ 평균 < 1.5 이고 🎯2 영상 없음)은 목록에서 뺌(모은 기록은 남김) · 통과하면 학습 몫으로
    ② 오늘 몫(YouTube 3 · TikTok 2 · Instagram 2)만 새로 넣음 — 두 출처 이상 겹친 후보 먼저
    — 넣는 후보: 우리 분야 · ★ 평균 1.5 이상 또는 🎯 평균 1 이상 · 아직 추적 · 시험 · 빼기 안 한 곳 · 우리 팀 · 어린이용 빼고(build 에서 이미 뺌)
    — TikTok: 하루 1번만 읽힘(tiktok.collect 가 같은 날 다시 안 읽음) · 최근 이틀 막힘이 TT_BLOCK_PAUSE 곳 넘으면 새로 안 넣음
    — Instagram: 프로 계정(business_discovery)만 · 개인 계정은 [추가] 버튼으로만. 반환 {"on", "in", "out", "keep", "skip"}"""
    out = {"on": TRIAL_FLAG.exists(), "in": [], "out": [], "keep": [], "skip": {}}
    if not out["on"]:
        return out
    import sources
    ensure(conn)
    day = now().strftime("%Y-%m-%d")
    cut = (now() - timedelta(days=TRIAL_DAYS)).isoformat(timespec="seconds")
    chans = {}
    for c in (report or {}).get("channels") or []:
        pl = c.get("platform") or "youtube"
        k = c.get("id") if pl == "youtube" else str(c.get("handle") or "").lstrip("@").lower()
        if k:
            chans[(pl, k)] = c
    # ① 7일 판정
    try:
        L = sources.read_list()
    except Exception:
        L = None
    lmap = {}
    for x in L or []:
        try:
            k = sources._key(x["entry"])
        except Exception:
            k = None
        if k:
            lmap[k] = x
    cut14 = (now() - timedelta(days=TRIAL_DAYS * 2)).isoformat(timespec="seconds")
    for p, key, at in conn.execute("SELECT platform, id, at FROM suggest_state WHERE state='trial' AND at < ?", (cut,)).fetchall():
        if L is None:
            break  # 목록을 못 읽은 날은 판정 안 함
        lx = lmap.get(sources._key(canon_url(p, key)))
        if lx is not None and (lx.get("own") or lx.get("source") != "txt" or TRIAL_MEMO not in str(lx.get("memo") or "")):
            set_state(conn, p, key, "trial_keep", "사람이 목록에서 바꿈 · 자동으로 안 뺌")  # 우리 팀 표시 · 다시 넣음 · 시트 줄은 사람 것
            _learn_mark(conn, p, key, "done", f"{TRIAL_LABEL} · 사람이 남김")
            out["keep"].append(f"{p}:{key}")
            continue
        st, lv2, n = _trial_rows(chans.get((p, key)) or {})
        if not n and at >= cut14:  # 아직 모은 영상이 없으면 판단을 미룸(다음 날 다시 · 14일 넘도록 없으면 뺌)
            continue
        st = st or 0
        if n and (st >= 1.5 or lv2):
            set_state(conn, p, key, "trial_keep", f"7일 시험 통과 · ★ {st:.1f} · 🎯2 {lv2}")
            _learn_mark(conn, p, key, "done", f"{TRIAL_LABEL} 통과 · ★ {st:.1f}")
            out["keep"].append(f"{p}:{key}")
            continue
        if lx is not None:
            try:
                if not sources.remove_entry(canon_url(p, key)):
                    continue
            except Exception:
                continue  # 못 지웠으면 다음 날 다시
        _deactivate(conn, p, key)  # 모은 기록은 남김
        why = f"취향 낮음 · ★ {st:.1f}" if n else "14일 동안 영상을 못 모음"
        set_state(conn, p, key, "trial_out", f"7일 시험 끝 · {why}")
        _learn_mark(conn, p, key, "trial_out", f"{TRIAL_LABEL} 끝 · {why} · 뺌")
        out["out"].append(f"{p}:{key}")
    # ② 오늘 몫
    tried = {(p, k) for p, k in conn.execute("SELECT platform, id FROM suggest_state")}  # 시험 · 빼기 · 추가 · 한 번이라도 다룬 곳
    tried |= {("youtube", r[0]) for r in conn.execute("SELECT channel_id FROM channels")}  # 목록에 한 번이라도 있었던 곳(우리 팀 포함)
    tried |= {("tiktok", (r[0] or "").lstrip("@").lower()) for r in conn.execute("SELECT handle FROM tt_accounts")}
    tried |= {("instagram", (r[0] or "").lower()) for r in conn.execute("SELECT handle FROM ig_accounts")}
    import taste
    tried |= {("tiktok", h.lstrip("@").lower()) for h in taste.OWN_TT} | {("instagram", h.lower()) for h in taste.OWN_IG}
    for (kp, kv), lx in lmap.items():  # 지금 목록 줄(@이름 줄 포함 · 우리 팀 줄 포함)
        tried.add((kp, kv.lstrip("@")))
    others = [x for x in (L or []) if x["platform"] in ("tiktok", "instagram")]
    if L is None:
        conn.commit()
        return out
    room = {"tiktok": 200 - sum(1 for x in others if x["platform"] == "tiktok"),
            "instagram": 150 - sum(1 for x in others if x["platform"] == "instagram")}
    try:
        import tiktok, instagram
        room = {"tiktok": tiktok.TT_MAX_ACCOUNTS - sum(1 for x in others if x["platform"] == "tiktok"),
                "instagram": instagram.IG_MAX_ACCOUNTS - sum(1 for x in others if x["platform"] == "instagram")}
    except Exception:
        pass
    tt_block = conn.execute("SELECT COUNT(*) FROM tt_accounts WHERE status IN ('ratelimit','error') AND last_try >= ?",
                            ((now() - timedelta(days=1)).strftime("%Y-%m-%d"),)).fetchone()[0]
    items = ((report or {}).get("suggest") or {}).get("items") or []
    items = sorted(items, key=lambda x: (-min(len(x.get("sources") or []), 2), -(x.get("score") or 0)))  # 두 출처 이상 먼저
    for p in PLATS:
        if TRIAL_OFF[p].exists():
            out["skip"][p] = "꺼 둠"
            continue
        if p == "tiktok" and tt_block >= TT_BLOCK_PAUSE:
            out["skip"][p] = f"최근 막힘 {tt_block}곳 · 쉼"
            continue
        done_today = _tlog(conn, day, p, "add")  # 오늘 넣은 수(사람이 그 뒤 빼도 다시 안 채움)
        for x in items:
            if done_today >= TRIAL_PER_DAY[p]:
                break
            if p != "youtube" and room.get(p, 0) <= 0:
                out["skip"][p] = "목록이 꽉 참"
                break
            key = x.get("id") if p == "youtube" else str(x.get("id") or "").lstrip("@").lower()
            hk = str(x.get("handle") or "").lstrip("@").lower()
            if p == "youtube" and (("youtube", key.lower()) in tried or (hk and ("youtube", hk) in tried)):
                continue  # 목록에 @이름 줄로 이미 있음
            if x.get("platform") != p or x.get("field") is not True or x.get("kids") or not key or (p, key) in tried or not valid_key(p, key):
                continue
            if not ((x.get("stars_avg") or 0) >= 1.5 or (x.get("like_us_avg") or 0) >= 1):
                continue
            if p == "instagram":
                if conn.execute("SELECT 1 FROM suggest_ig WHERE handle=? AND kind IN ('pro','personal')", (key,)).fetchone() is None if _has(conn, "suggest_ig") else True:
                    if _tlog(conn, day, p, "igcheck") >= IG_PRO_CHECK:  # 하루 확인 수(여러 번 돌아도 합쳐서)
                        continue
                    conn.execute("INSERT INTO trial_log VALUES (?,?,?,?)", (day, p, key, "igcheck"))
                if _ig_pro(conn, key, log) is not True:
                    continue  # 개인 계정 · 모름 → 자동으로 안 넣음([추가] 버튼으로만)
                import celeb
                if celeb.check_ig(conn, key, "trial", log):
                    continue  # 연예인 · 유명인(확실 · 의심) → 자동으로 안 넣음(후보에는 표시와 함께 남음 · 12/21 사용자 결정)
            try:
                sources.add_entry(canon_url(p, key), False, TRIAL_MEMO)
            except ValueError:
                continue
            set_state(conn, p, key, "trial", TRIAL_MEMO)
            _learn_mark(conn, p, key, "trial", TRIAL_LABEL)
            conn.execute("INSERT INTO trial_log VALUES (?,?,?,?)", (day, p, key, "add"))
            if "tracker_search" in (x.get("sources") or []):  # 12/21: 되살린 취향 검색에서 온 곳(효과 숫자 · autolearn.summary)
                conn.execute("INSERT INTO trial_log VALUES (?,?,?,?)", (day, p, key, "src_search"))
            tried.add((p, key))
            out["in"].append(f"{p}:{key}")
            done_today += 1
            if p != "youtube":
                room[p] -= 1
    conn.commit()
    if out["in"] or out["out"] or out["keep"]:
        log(f"  · 추천 후보 7일 시험(자동 추가): 새로 {len(out['in'])}곳 · 통과 {len(out['keep'])}곳 · 시험 끝나 뺌 {len(out['out'])}곳")
    return out


def trial_map(conn):
    """{(platform, key): {"since": 날짜, "until": 날짜, "state": trial|trial_keep}} — 화면 · 보기 사본 '자동 추가 · 7일 시험' 표시용"""
    try:
        rows = conn.execute("SELECT platform, id, state, at FROM suggest_state WHERE state IN ('trial','trial_keep')").fetchall()
    except Exception:
        return {}
    out = {}
    for p, k, st, at in rows:
        try:
            d = datetime.fromisoformat(at)
        except (TypeError, ValueError):
            continue
        out[(p, k)] = {"state": st, "since": d.strftime("%Y-%m-%d"), "until": (d + timedelta(days=TRIAL_DAYS)).strftime("%Y-%m-%d")}
    return out


# ───────────────────────── 추천 채널 칸 후보의 대표 영상(★ · 🎯 재료 · 하루 ≤20단위 · 12/8 · 총괄) ─────────────────────────
REP_UNITS = 20   # playlistItems(채널마다 1) + videos(50개 1) 합


def rep_videos(conn, log=lambda s: None):
    """tracker_sections 후보 중 영상 제목이 없는 채널 → 업로드 목록 최근 1개(playlistItems) → videos 묶어 1번 → suggest_vid · 반환 채널 수"""
    from yt import YT, pt_date
    ensure(conn)
    try:
        ch = conn.execute("SELECT s.channel_id FROM suggest_chan s WHERE s.title IS NOT NULL AND COALESCE(s.mfk,0)=0").fetchall()
    except Exception:
        return 0
    have = {r[0] for r in conn.execute("SELECT DISTINCT channel_id FROM suggest_vid WHERE channel_id IS NOT NULL AND title IS NOT NULL")}
    tried = set()
    try:
        tried = {r[0] for r in conn.execute("SELECT channel_id FROM suggest_rep")}
    except Exception:
        conn.execute("CREATE TABLE IF NOT EXISTS suggest_rep (channel_id TEXT PRIMARY KEY, video_id TEXT, at TEXT)")
    links = {}
    for (lk,) in conn.execute("SELECT links FROM suggest_sections"):
        try:
            for x in json.loads(lk or "[]"):
                links[x] = links.get(x, 0) + 1
        except ValueError:
            pass
    todo = sorted((c for (c,) in ch if c not in have and c not in tried and UC_RE.fullmatch(c or "")), key=lambda c: -links.get(c, 0))
    used = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method IN ('suggest:playlistItems','suggest:rep:videos')",
                        (pt_date(),)).fetchone()[0]
    yt = YT(conn, bucket="suggest")
    got, vids = 0, {}
    for cid in todo:
        if used + 2 > REP_UNITS:  # videos 묶음 1단위 몫 남김
            break
        ts = now().isoformat(timespec="seconds")
        try:
            items = yt.get("playlistItems", {"part": "contentDetails", "playlistId": "UU" + cid[2:], "maxResults": "1"}).get("items", [])
        except Exception:
            items = []
        used += 1
        v = ((items[0].get("contentDetails") or {}).get("videoId") if items else None)
        conn.execute("INSERT OR REPLACE INTO suggest_rep VALUES (?,?,?)", (cid, v, ts))
        if v:
            vids[v] = cid
        conn.commit()
    if vids:
        yt.bucket = "suggest:rep"  # quota 이름 'suggest:rep:videos' 처럼 따로 셈(위 used 에 더함)
        try:
            data = yt.get("videos", {"part": "snippet,status", "id": ",".join(list(vids)[:50])})
        except Exception:
            data = {}
        ts = now().isoformat(timespec="seconds")
        for it in data.get("items", []):
            sn, st = it.get("snippet") or {}, it.get("status") or {}
            conn.execute("INSERT OR REPLACE INTO suggest_vid VALUES (?,?,?,?,?,?,?)",
                         (it.get("id"), sn.get("channelId") or vids.get(it.get("id")), _txt(sn.get("channelTitle"), 80), _txt(sn.get("title"), 200),
                          json.dumps([_txt(t, 40) for t in (sn.get("tags") or [])[:20]], ensure_ascii=False),
                          int(bool(st["madeForKids"])) if "madeForKids" in st else None, ts))
            got += 1
        conn.commit()
    if yt.run_units:
        try:
            yt.write_log("(추천 후보 · 대표 영상)")
        except Exception:
            pass
    log(f"  · 추천 채널 칸 후보 대표 영상 {got}개 확인")
    return got
