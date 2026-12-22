"""추적 중인 YouTube 채널 소개글에서 TikTok · Instagram 계정 주소를 모아 '추천 후보'로만 보여 줘요(2026-12-07).

- 재료: channels.list 의 snippet.description(채널 수집 때 이미 받는 값 · 추가 단위 0).
- 채널 '정보' 화면의 링크 칸은 YouTube API 로 안 나와서 못 봐요(소개글에 적힌 주소만).
- 자동으로 목록에 넣지 않아요. 화면에서 사람이 [넣기]를 눌러야 들어가요.
- Instagram 은 비즈니스 · 크리에이터(프로페셔널) 계정만 모을 수 있어요(넣어 봐야 알 수 있음).
"""
import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
TT_RE = re.compile(r"tiktok\.com/(@[A-Za-z0-9._]{2,24})", re.I)
IG_RE = re.compile(r"instagram\.com/([A-Za-z0-9._]{1,30})", re.I)
IG_RESERVED = {"p", "reel", "reels", "explore", "stories", "accounts", "direct", "tv", "about", "developer", "legal", "share"}


def ensure_tables(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS social_cands (
        platform TEXT, handle TEXT, url TEXT, channel_id TEXT, channel_title TEXT, found_at TEXT, seen_at TEXT,
        PRIMARY KEY (platform, handle, channel_id))""")


def find(text):
    """소개글 → [(플랫폼, 이름, 주소)]"""
    out, seen = [], set()
    for h in TT_RE.findall(text or ""):
        h = h.rstrip(".")
        if len(h) >= 3 and ("tiktok", h.lower()) not in seen:
            seen.add(("tiktok", h.lower()))
            out.append(("tiktok", h, f"https://www.tiktok.com/{h}"))
    for h in IG_RE.findall(text or ""):
        h = h.rstrip(".")
        if h and h.lower() not in IG_RESERVED and re.search(r"[A-Za-z0-9]", h) and ("instagram", h.lower()) not in seen:
            seen.add(("instagram", h.lower()))
            out.append(("instagram", h, f"https://www.instagram.com/{h}/"))
    return out


def save_from_channel(conn, ch):
    """channels.list 결과 하나에서 소개글 주소를 찾아 저장(같은 것은 seen_at 만 새로)"""
    ensure_tables(conn)
    sn = ch.get("snippet") or {}
    now = datetime.now(KST).isoformat(timespec="seconds")
    for plat, h, url in find(sn.get("description")):
        conn.execute("""INSERT INTO social_cands VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(platform, handle, channel_id) DO UPDATE SET channel_title=excluded.channel_title, seen_at=excluded.seen_at""",
                     (plat, h.lower(), url, ch.get("id"), sn.get("title"), now, now))



# 팀 TikTok 좋아요 · 즐겨찾기에서 뽑은 추천 후보(루트 '틱톡_팔로잉_좋아요_저장_분석_2026-12-07.md' §2-B · 사용자가 고름 · 자동으로 넣지 않음)
TEAM_TT = {
    "팀 좋아요 · 즐겨찾기에 2번 이상": ['topbeatz6', 'xaxoym', 'justdanylul', '7777tanjiro7777', 'goofgoobgoobler8901', 'itsdondada', 'armoredjourney', 'xiao_huang_lian'],
    "팀 좋아요 · 즐겨찾기 · 팔로워 100만 이상": ['jennifer.coppen', 'n1ckwilkins', 'k.prezzi', 'marvinblend', 'sirrr.r', 'funochi', 'yoaovelo', 'shondoii', 'lookout3d', 'dfantola', 'allaboutmovies.id', 'jasminechiswell', 'duolingo', 'ponciklendin', 'aydenmekus', 'collinskey', 'snauzk', 'iambiggroove', 'grumpyleanneandmaitland', 'justinyi_', 'cg5beats', 'angelinazhq', 'jazecinema', 'nirami1', 'rama.spirits', 'le_roi_des_punu', 'thanhmeo.18', 'gonjutsu', 'mr_papucho', 'goodalldayy04', 'notfromco', 'theplumpcover7', 'neural.max', 'drawzillazzz', 'frrfrrhouse', 'otman.artpen', 'guinutil', 'axel_dudee', 'wansditz', 'ft_bhv', 'sketyanims', 'siegetales', 'sasasasasasa078', 'estelle.diary', 'simulando_fatos', 'bobateakz', 'izzybnart', 'jaydaddy.jm', 'kieaker', 'affar.lame'],
}

def payload(conn, tracked_tt=(), tracked_ig=(), active_ids=None):
    """화면용: 플랫폼별 후보 목록(지금 추적 중인 채널에서 찾은 것만 · 이미 추적 중이면 표시)"""
    ensure_tables(conn)
    rows = conn.execute("SELECT platform, handle, url, channel_id, channel_title FROM social_cands ORDER BY platform, handle").fetchall()
    out = {}
    for plat, h, url, cid, ct in rows:
        if active_ids is not None and cid not in active_ids:
            continue
        x = out.setdefault((plat, h), {"platform": plat, "handle": h, "url": url, "from": [], "tracked": False})
        x["from"].append(ct or cid)
        x["tracked"] = h in (tracked_tt if plat == "tiktok" else tracked_ig)
    items = sorted(out.values(), key=lambda x: (x["platform"], -len(x["from"]), x["handle"]))
    team = []
    for grp, hs in TEAM_TT.items():
        for h in hs:
            hh = "@" + h.lower()
            team.append({"platform": "tiktok", "handle": hh, "url": f"https://www.tiktok.com/{hh}", "group": grp, "tracked": hh in tracked_tt})
    return {"tiktok": [x for x in items if x["platform"] == "tiktok"], "instagram": [x for x in items if x["platform"] == "instagram"],
            "tiktok_team": team,
            "note": "추적 중인 YouTube 채널 소개글에 적힌 주소만 모아요(채널 '정보'의 링크 칸은 API 로 안 나와요) · 자동으로 넣지 않아요"}
