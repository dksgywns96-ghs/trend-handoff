"""TOP '전체 기간(2024~)' — 역대 누적 조회수 모으기 (2026-12-08 · 총괄 승인 · 계획 ops_check/개선제안/전체기간_누적_2026-12-08.md)

- YouTube: 추적 채널 → 넓은 목록(월별 Top 100 · 대시보드 trends.db · 비슷한 채널 후보 중 애니·게임 채널 · 채널 총 조회수 큰 순 · 상한 1,000)
  의 2024-01-01 이후 영상. 채널 '올린 영상' 목록(playlistItems 1단위/50개) + videos.list(1단위/50개)만 써요. search.list 0.
- 하루 최대 DAILY_UNITS(1,500)단위 · quota 표 오늘 합계가 STOP_TOTAL(9,000)을 넘으면 그날은 멈춤.
  할당량은 quota 표에 'alltime:<method>' 로 따로 적어요(yt.YT bucket).
- 채널마다 다음 쪽 표지(page_token)를 남겨 두고 다음 날 이어서 읽어요(한 번에 다 못 읽어도 됨).
- 장르(anime_game): 분류 1(영화·애니) · 20(게임) 또는 제목 · 태그 말 → 1. 애매한 것(애니·게임 채널의 다른 분류 영상 · 위 순위인데
  말이 안 맞는 것)만 맥 claude -p(haiku · 비용 0)로 묻고, 답이 없으면 0.
- 누적 조회수 다시 읽기: 위 2,000개만 30일에 한 번(약 40단위).
- 밖으로: data/alltime_export.json(맥 안 · 평문) → snapshot.mjs 가 data/alltime.enc 로 암호화해 올려요(우리 팀 영상 포함 · 평문 X).
"""
import json
import re
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from yt import YT, QuotaExceeded, pt_date, scrub

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DB = HERE / "data" / "tracker.db"
OUT = HERE / "data" / "alltime_export.json"
LOG = HERE / "logs" / "alltime.log"
KST = timezone(timedelta(hours=9))

SINCE = "2024-01-01T00:00:00Z"
UC_RE = re.compile(r"UC[0-9A-Za-z_-]{22}")
DAILY_UNITS = 1500      # 하루 이 몫(총괄 승인)
STOP_TOTAL = 9000       # quota 표 오늘 합계가 이걸 넘으면 그날은 멈춤
WIDE_MAX = 1000         # 넓은 목록 상한(채널)
REREAD_TOP = 2000       # 한 달에 한 번 다시 읽는 위 N개
REREAD_DAYS = 30
TOP_N = 500             # 밖으로: 플랫폼마다 위 500 × (전체 · 애니·게임)
YEAR_N = 200            # + 연도마다 위 200 × (전체 · 애니·게임) — 연도 칩을 눌러도 위 200은 늘 있게
CLAUDE = "/opt/homebrew/bin/claude"

AG_CATS = {"1", "20"}   # Film & Animation · Gaming (채널 판정 때 단서)
AG_RE = re.compile(
    r"anime|animation|animated|cartoon|\btoons?\b|애니|만화|アニメ|动画|動畫|番剧|"
    r"roblox|rblx|로블록스|ロブロックス|minecraft|마인크래프트|마크 |マイクラ|fortnite|gacha|가챠|ガチャ|"
    r"gaming|gameplay|let'?s play|walkthrough|speedrun|video ?games?|mobile games?|indie games?|게임 ?실황|게임 ?애니|ゲーム実況|游戏实况|"
    r"pok[eé]mon|포켓몬|ポケモン|genshin|원신|zelda|mario|마리오|sonic|among us|fnaf|five nights|poppy playtime|"
    r"skibidi|brawl stars|브롤|clash royale|clash of clans|pubg|배그|valorant|발로란트|league of legends|롤 |"
    r"brookhaven|blox ?fruits?|bedwars|adopt me|grow a garden|steal a brainrot|99 ?nights?|\bdoors\b|"
    r"undertale|hollow knight|terraria|stardew|overwatch|apex legends|call of duty|\bgta\b|gta ?[56v]|"
    r"one piece|원피스|naruto|나루토|demon slayer|귀멸|jujutsu|주술회전|dragon ball|드래곤볼|attack on titan|진격의 거인|"
    r"spy ?x ?family|chainsaw man|bleach|my hero academia|blue lock|블루록|frieren|프리렌|dandadan|단다단|"
    r"vtuber|버튜버|hololive|홀로라이브|nijisanji|\bmmd\b|osu!|vocaloid|보컬로이드|hatsune miku|하츠네 미쿠|"
    r"blender|2d animation|3d animation|stop ?motion|claymation",
    re.I)

AI_PROMPT = """다음은 YouTube · TikTok · Instagram 채널(계정)마다 이름과 조회수가 높은 영상 제목 몇 개예요.
각 채널이 주로 '애니메이션 · 게임' 채널인지 골라 주세요.
애니메이션 · 게임 = 애니메이션(2D · 3D · 만화 · 스틱맨 · 클레이 · 애니 캐릭터 단편) · 게임 플레이 · 게임 속 이야기(로블록스 · 마인크래프트 등) · 게임 · 애니 밈 · 버튜버 채널.
아님 = 사람이 직접 나오는 실사 채널(브이로그 · 먹방 · 챌린지 · 예능 · 몰래카메라 · 실사 놀이 · 인형 · 마술) · 뉴스 · 음악 · 스포츠 · 영화 예고편 채널.
제목에 게임 · 애니 이름이 있어도 사람이 실제로 하는 영상이 대부분이면 아님. 애매하면 false.
JSON 배열 하나로만 답해요: [{"i":번호,"ag":true 또는 false}]
{items}"""


def log(msg):
    LOG.parent.mkdir(exist_ok=True)
    line = f"{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} · {msg}"
    print(line)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def ensure(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS at_channels (
        platform TEXT, channel_id TEXT, title TEXT, source TEXT, prio INTEGER, total_views INTEGER, uploads TEXT,
        page_token TEXT, done INTEGER DEFAULT 0, n_videos INTEGER DEFAULT 0, own INTEGER DEFAULT 0, ag_share REAL,
        added_at TEXT, last_at TEXT, error TEXT, PRIMARY KEY (platform, channel_id));
    CREATE TABLE IF NOT EXISTS at_videos (
        platform TEXT, video_id TEXT, channel_id TEXT, channel TEXT, title TEXT, url TEXT, thumb TEXT, thumb_local TEXT,
        published TEXT, duration_s INTEGER, views INTEGER, likes INTEGER, comments INTEGER, category TEXT, tags TEXT,
        anime_game INTEGER, ag_src TEXT, own INTEGER DEFAULT 0, read_at TEXT, PRIMARY KEY (platform, video_id));
    CREATE INDEX IF NOT EXISTS at_videos_views ON at_videos (platform, views DESC);
    CREATE TABLE IF NOT EXISTS at_meta (k TEXT PRIMARY KEY, v TEXT);
    """)
    have = {r[1] for r in conn.execute("PRAGMA table_info(at_videos)")}
    for col, typ in (("code", "TEXT"), ("views_ext", "INTEGER"), ("src", "TEXT")):
        if col not in have:  # code = IG 게시물 코드(주소의 /reel/<code>/) · views_ext = 화면에서 읽은 재생수 · src = 어디서 왔나(12/8)
            conn.execute(f"ALTER TABLE at_videos ADD COLUMN {col} {typ}")
    conn.commit()


def meta(conn, k, v=None):
    if v is None:
        r = conn.execute("SELECT v FROM at_meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None
    conn.execute("INSERT OR REPLACE INTO at_meta VALUES (?,?)", (k, str(v)))
    conn.commit()


def _int(x):
    """숫자 칸: 0 이상 10조 미만만(바깥에서 받은 값 · 12/8 보안 점검)"""
    try:
        v = int(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if 0 <= v < 10 ** 13 else None


def _dur(iso):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def genre_rule(cat, title, tags):
    """1 = 애니·게임(분류 20 게임 · 또는 제목 · 태그 말) · None = 영상만으로는 모름 → 채널 판정(classify)을 따름.
    분류 1(영화·애니)은 실사 채널도 많이 써서 영상 하나만으로는 정하지 않고, 채널 판정 때 단서로만 써요."""
    if str(cat or "") == "20":
        return 1
    text = (title or "") + " " + " ".join((tags or [])[:15])
    return 1 if AG_RE.search(text) else None


# ------------------------------------------------------------------ YouTube 할당량
def _units_today(conn):
    day = pt_date()
    total = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=?", (day,)).fetchone()[0]
    mine = conn.execute("SELECT COALESCE(SUM(units),0) FROM quota WHERE pt_date=? AND method LIKE 'alltime:%'", (day,)).fetchone()[0]
    return total, mine


class Budget:
    def __init__(self, conn, daily=DAILY_UNITS):
        self.conn, self.daily = conn, daily

    def left(self):
        total, mine = _units_today(self.conn)
        if total >= STOP_TOTAL:
            return 0
        return max(0, min(self.daily - mine, STOP_TOTAL - total))


# ------------------------------------------------------------------ YouTube 채널 목록
def _tracked(conn):
    rows = conn.execute("""SELECT channel_id, title, uploads, own FROM channels WHERE active=1 AND channel_id LIKE 'UC%'
                           ORDER BY own DESC, sort""").fetchall()
    return rows


def sync_tracked(conn):
    """추적 채널을 at_channels 에 넣음(prio 0 = 우리 팀 · 1 = 추적)"""
    now = datetime.now(KST).isoformat(timespec="seconds")
    n = 0
    for cid, title, uploads, own in _tracked(conn):
        prio = 0 if own else 1
        cur = conn.execute("SELECT prio FROM at_channels WHERE platform='youtube' AND channel_id=?", (cid,)).fetchone()
        if cur is None:
            conn.execute("""INSERT INTO at_channels (platform, channel_id, title, source, prio, uploads, own, added_at)
                            VALUES ('youtube',?,?,?,?,?,?,?)""", (cid, title, "tracked", prio, uploads or "UU" + cid[2:], int(own or 0), now))
            n += 1
        else:
            conn.execute("""UPDATE at_channels SET title=?, own=?, uploads=COALESCE(?, uploads, 'UU' || substr(channel_id, 3)),
                            done=CASE WHEN prio>=3 THEN 0 ELSE done END,
                            prio=MIN(prio, ?), source=CASE WHEN ?<=1 THEN 'tracked' ELSE source END WHERE platform='youtube' AND channel_id=?""",
                         (title, int(own or 0), uploads, prio, prio, cid))  # 받기로만 알던 채널(prio 3 · done 1)이 추적이 되면 처음부터 깊게 읽음(12/14)
    conn.commit()
    return n


def _wide_seeds(conn):
    """이미 가진 자료에서 애니·게임 채널 후보 → {channel_id: 제목} · 영상 id 만 아는 것은 [video_id]"""
    chans, vids = {}, set()
    # 1) 월별 인기 영상 Top 100(나라 · 달마다 · channelId · cat · tags 가 들어 있음)
    for f in sorted((ROOT / "youtube_monthly" / "plain" / "data").glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for it in (d.get("items") or []) + (d.get("pool") or []) if isinstance(d, dict) else []:
            if not isinstance(it, dict):
                continue
            cid = it.get("channelId")
            if cid and str(cid).startswith("UC") and genre_rule(it.get("cat"), it.get("title"), it.get("tags")):
                chans.setdefault(cid, it.get("channel") or "")
    # 2) 비슷한 채널 후보(계정 추적 · 애니 · 로블록스 쪽에서 찾은 것)
    for cid, title in conn.execute("SELECT channel_id, title FROM suggest_chan WHERE channel_id LIKE 'UC%'"):
        chans.setdefault(cid, title or "")
    # 3) 대시보드 trends.db(쇼츠 순위 · 인기 영상 · 주간) — 영상 id 만 있음 → videos.list 로 채널 · 분류 확인
    tdb = ROOT / "data" / "trends.db"
    if tdb.exists():
        try:
            t = sqlite3.connect(f"file:{tdb}?mode=ro", uri=True, timeout=10)
            for (vid,) in t.execute("SELECT DISTINCT external_id FROM items WHERE platform='youtube' AND kind IN ('shorts','video','week')"):
                if vid and re.fullmatch(r"[\w-]{11}", vid):
                    vids.add(vid)
            t.close()
        except sqlite3.Error:
            pass
    # 4) 키워드 자료(data/market · 영상 주소)
    for f in (ROOT / "data" / "market").glob("*youtube*.json"):
        try:
            txt = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for m in re.finditer(r"(?:watch\?v=|youtu\.be/|/shorts/)([\w-]{11})", txt):
            vids.add(m.group(1))
    return chans, vids


def build_wide(conn, yt, budget):
    """넓은 목록을 한 번(또는 7일마다) 만들어 at_channels 에 prio 2 로 넣음 · 채널 총 조회수 큰 순 · 상한 WIDE_MAX"""
    last = meta(conn, "yt_wide_built")
    if last and last > (datetime.now(KST) - timedelta(days=7)).isoformat():
        return 0
    chans, vids = _wide_seeds(conn)
    known = {r[0] for r in conn.execute("SELECT video_id FROM videos")}
    vids = [v for v in vids if v not in known]
    # 영상 id → 채널(분류가 애니·게임인 영상의 채널만)
    for i in range(0, len(vids), 50):
        if budget.left() < 5:
            return 0
        try:
            data = yt.get("videos", {"part": "snippet", "id": ",".join(vids[i:i + 50]), "maxResults": "50"})
        except Exception as e:
            log(f"넓은 목록 영상 확인 실패: {scrub(e)[:120]}")
            break
        for it in data.get("items", []):
            sn = it.get("snippet", {})
            if genre_rule(sn.get("categoryId"), sn.get("title"), sn.get("tags")):
                chans.setdefault(sn.get("channelId"), sn.get("channelTitle") or "")
    have = {r[0] for r in conn.execute("SELECT channel_id FROM at_channels WHERE platform='youtube' AND prio<=1")}
    cids = [c for c in chans if c and c not in have]
    info = {}
    for i in range(0, len(cids), 50):
        if budget.left() < 5:
            return 0
        try:
            for it in yt.get("channels", {"part": "snippet,statistics,contentDetails", "id": ",".join(cids[i:i + 50]),
                                          "maxResults": "50"}).get("items", []):
                info[it["id"]] = it
        except Exception as e:
            log(f"넓은 목록 채널 확인 실패: {scrub(e)[:120]}")
            break
    ranked = sorted(info.values(), key=lambda it: -(_int(it.get("statistics", {}).get("viewCount")) or 0))[:WIDE_MAX]
    now = datetime.now(KST).isoformat(timespec="seconds")
    n = 0
    for it in ranked:
        cid = it["id"]
        up = it.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads") or "UU" + cid[2:]
        tv = _int(it.get("statistics", {}).get("viewCount"))
        cur = conn.execute("SELECT 1 FROM at_channels WHERE platform='youtube' AND channel_id=?", (cid,)).fetchone()
        if cur:  # 월별 묶음 · 받기로만 알던 채널(prio 3)은 넓은 목록으로 올려 깊게 읽음
            conn.execute("""UPDATE at_channels SET total_views=?, uploads=COALESCE(uploads, ?),
                done=CASE WHEN prio>=3 THEN 0 ELSE done END, source=CASE WHEN prio>=3 THEN 'wide' ELSE source END, prio=MIN(prio, 2)
                WHERE platform='youtube' AND channel_id=?""", (tv, up, cid))
        else:
            conn.execute("""INSERT INTO at_channels (platform, channel_id, title, source, prio, total_views, uploads, own, added_at)
                            VALUES ('youtube',?,?,'wide',2,?,?,0,?)""", (cid, it.get("snippet", {}).get("title"), tv, up, now))
            n += 1
    conn.commit()
    meta(conn, "yt_wide_built", now)
    log(f"넓은 목록: 후보 {len(chans)}채널 · 확인 {len(info)} · 새로 {n}곳(상한 {WIDE_MAX} · 총 조회수 순)")
    return n


# ------------------------------------------------------------------ YouTube 영상 읽기
def _save_videos(conn, items, cid, chan_title, own):
    now = datetime.now(KST).isoformat(timespec="seconds")
    for it in items:
        sn, st, cd = it.get("snippet", {}), it.get("statistics", {}), it.get("contentDetails", {})
        pub = sn.get("publishedAt") or ""
        if pub < SINCE or sn.get("liveBroadcastContent") in ("live", "upcoming"):
            continue
        tags = sn.get("tags") or []
        th = sn.get("thumbnails", {})
        thumb = (th.get("medium") or th.get("high") or th.get("default") or {}).get("url")
        ag = genre_rule(sn.get("categoryId"), sn.get("title"), tags)
        conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, duration_s,
                views, likes, comments, category, tags, anime_game, ag_src, own, read_at)
                VALUES ('youtube',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(platform, video_id) DO UPDATE SET title=excluded.title, thumb=excluded.thumb, views=excluded.views,
                likes=excluded.likes, comments=excluded.comments, category=excluded.category, tags=excluded.tags, own=excluded.own,
                channel=excluded.channel, read_at=excluded.read_at,
                anime_game=CASE WHEN at_videos.ag_src='ai' THEN at_videos.anime_game ELSE excluded.anime_game END,
                ag_src=CASE WHEN at_videos.ag_src='ai' THEN 'ai' ELSE excluded.ag_src END""",
                     (it["id"], cid, chan_title or sn.get("channelTitle"), sn.get("title"),
                      f"https://www.youtube.com/watch?v={it['id']}", thumb, pub, _dur(cd.get("duration")),
                      _int(st.get("viewCount")), _int(st.get("likeCount")), _int(st.get("commentCount")),
                      sn.get("categoryId"), json.dumps(tags[:20], ensure_ascii=False), ag, "rule" if ag else None, int(own or 0), now))
    conn.commit()


RECALL_DEEP_MIN = 100_000_000   # 놓친 큰 영상이 이만큼(1억) 넘으면 그 채널도 깊게 읽기(prio 2 · 12/14 총괄)
RECALL_DEEP_DAY = 5             # 하루에 깊게 읽기로 올리는 놓친 채널 상한
RECALL_EXTRA = {"dqCGNrQ6N_o"}  # 12/14 사용자 지적(MYTHRA · 1.14억) · 한 번 들어오면 at_videos 에 남아 다시 안 부름


def recall_pull(conn, yt, budget):
    """놓친 큰 영상(총괄 recall 기록 auto.missing · suggest.recall_missing) 중 at_videos 에 없는 YouTube 영상 → videos.list(50개 1단위)로 바로 넣기
    → 전체 기간 TOP 에 바로 보임 · 어린이용(madeForKids) 은 뺌 · 그 영상이 1억 넘으면 채널도 깊게 읽기(prio 2 · 하루 5곳) · 반환 넣은 영상 수"""
    import suggest
    want = dict(suggest.recall_missing())
    for v in RECALL_EXTRA:
        want.setdefault(v, {"views": 0, "src": "사용자 지적"})
    have = {r[0] for r in conn.execute(f"SELECT video_id FROM at_videos WHERE platform='youtube' AND video_id IN ({','.join('?' * len(want))})",
                                       list(want))} if want else set()
    need = [v for v in want if v not in have and meta(conn, f"recall_gone_{v}") is None]
    if not need:
        return 0
    n, deep = 0, 0
    today = datetime.now(KST).strftime("%Y-%m-%d")
    deep_used = int(meta(conn, f"recall_deep_{today}") or 0)
    for i in range(0, len(need), 50):
        if budget.left() < 1:
            break
        batch = need[i:i + 50]
        items = yt.get("videos", {"part": "snippet,statistics,contentDetails,status", "id": ",".join(batch)}).get("items", [])
        seen = set()
        for it in items:
            seen.add(it.get("id"))
            sn, st = it.get("snippet", {}), it.get("status", {})
            if st.get("madeForKids"):
                meta(conn, f"recall_gone_{it['id']}", "kids")
                continue
            cid = sn.get("channelId") or ""
            _save_videos(conn, [it], cid, sn.get("channelTitle"), 0)
            n += 1
            if not UC_RE.fullmatch(cid):
                continue
            _ensure_chan(conn, "youtube", cid, sn.get("channelTitle"), "recall")
            big = max(_int(it.get("statistics", {}).get("viewCount")) or 0, (want.get(it["id"]) or {}).get("views") or 0)
            if (big >= RECALL_DEEP_MIN or it["id"] in RECALL_EXTRA) and deep_used + deep < RECALL_DEEP_DAY:
                cur = conn.execute("SELECT prio FROM at_channels WHERE platform='youtube' AND channel_id=?", (cid,)).fetchone()
                if cur and cur[0] >= 3:
                    conn.execute("""UPDATE at_channels SET prio=2, done=0, source='recall', uploads=COALESCE(uploads, ?)
                                    WHERE platform='youtube' AND channel_id=?""", ("UU" + cid[2:], cid))
                    deep += 1
        for v in batch:
            if v not in seen:
                meta(conn, f"recall_gone_{v}", "gone")  # 지워짐 · 비공개 → 다시 안 물음
        conn.commit()
    if deep:
        meta(conn, f"recall_deep_{today}", str(deep_used + deep))
    log(f"놓친 큰 영상: {n}개 넣음 · 깊게 읽기로 올린 채널 {deep}곳")
    return n


RECALL_TT_DAY = 20   # TikTok 놓친 큰 영상 하루 읽기 상한(12/14 총괄 승인 · yt-dlp · 5~9초 쉼)


def recall_pull_tt(conn):
    """총괄 recall 기록의 TikTok 놓친 큰 영상(번호만) → yt-dlp 로 작성자 · 숫자 읽어 at_videos(tiktok · src recall) · 작성자는 suggest 가 후보로.
    막힘(403 · 429 · 캡차 · 로그인) 2번이면 멈춤 · 그 영상만 못 보는 오류는 recall_gone 으로 다시 안 물음 · 반환 넣은 수"""
    import random
    import suggest
    import tt_reread
    want = suggest.recall_missing_tt()
    if not want:
        return 0
    have = {r[0] for r in conn.execute(f"SELECT video_id FROM at_videos WHERE platform='tiktok' AND video_id IN ({','.join('?' * len(want))})", want)}
    today = datetime.now(KST).strftime("%Y-%m-%d")
    used = int(meta(conn, f"recall_tt_{today}") or 0)
    need = [v for v in want if v not in have and meta(conn, f"recall_gone_tt_{v}") is None][:max(0, RECALL_TT_DAY - used)]
    n = fails = 0
    for i, vid in enumerate(need):
        if i:
            time.sleep(random.uniform(*tt_reread.PAUSE))
        try:
            got = tt_reread.read_one(f"https://www.tiktok.com/@/video/{vid}")
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:160]
            if tt_reread.skip_why(msg):
                meta(conn, f"recall_gone_tt_{vid}", tt_reread.skip_why(msg))
                continue
            if tt_reread.BLOCK_RE.search(msg):
                fails += 1
                if fails >= tt_reread.STOP_AFTER:
                    log(f"TikTok 놓친 영상: 막힘 {fails}번 → 오늘은 멈춤")
                    break
            continue
        au = re.sub(r"[^a-z0-9._]", "", (got.get("author") or "").lower())
        if not au or got.get("views") is None:
            continue
        n += ingest_tt(conn, [{"id": vid, "author": au, "desc": got.get("desc"), "create": got.get("create"), "views": got["views"],
                               "likes": got.get("likes"), "comments": got.get("comments"), "cover": got.get("cover")}], "recall")
    meta(conn, f"recall_tt_{today}", str(used + len(need)))
    log(f"TikTok 놓친 큰 영상: {n}/{len(need)}개 넣음")
    return n


def _read_channel(conn, yt, budget, row):
    """채널 하나를 쪽마다 읽음(쪽마다 2단위) → True = 다 읽음 · False = 몫이 모자라 다음에"""
    cid, title, uploads, token, own = row
    pages = 0
    while True:
        if budget.left() < 3:
            return False
        params = {"part": "contentDetails", "playlistId": uploads or "UU" + cid[2:], "maxResults": "50"}
        if token:
            params["pageToken"] = token
        try:
            pl = yt.get("playlistItems", params)
        except RuntimeError as e:
            msg = scrub(e)
            if "HTTP 404" in msg or "playlistNotFound" in msg:
                conn.execute("UPDATE at_channels SET done=1, error=?, last_at=? WHERE platform='youtube' AND channel_id=?",
                             ("올린 영상 목록이 없음", datetime.now(KST).isoformat(timespec="seconds"), cid))
                conn.commit()
                return True
            raise
        items = pl.get("items", [])
        ids = [x["contentDetails"]["videoId"] for x in items if x.get("contentDetails", {}).get("videoId")]
        pubs = [x["contentDetails"].get("videoPublishedAt") or "" for x in items]
        if ids:
            data = yt.get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids), "maxResults": "50"})
            _save_videos(conn, data.get("items", []), cid, title, own)
        pages += 1
        token = pl.get("nextPageToken")
        oldest = min([p for p in pubs if p] or ["9999"])
        finished = (not token) or (oldest < SINCE)
        n = conn.execute("SELECT COUNT(*) FROM at_videos WHERE platform='youtube' AND channel_id=?", (cid,)).fetchone()[0]
        conn.execute("""UPDATE at_channels SET page_token=?, done=?, n_videos=?, last_at=?, error=NULL
                        WHERE platform='youtube' AND channel_id=?""",
                     (None if finished else token, int(finished), n, datetime.now(KST).isoformat(timespec="seconds"), cid))
        conn.commit()
        if finished:
            return True


def reread_top(conn, yt, budget):
    """위 REREAD_TOP 개 누적 조회수를 30일에 한 번 다시 읽음(약 40단위)"""
    last = meta(conn, "yt_reread")
    if last and last > (datetime.now(KST) - timedelta(days=REREAD_DAYS)).isoformat():
        return 0
    if not last:  # 처음 모으는 중에는 방금 읽은 것이라 첫 다시 읽기는 30일 뒤부터
        meta(conn, "yt_reread", datetime.now(KST).isoformat(timespec="seconds"))
        return 0
    rows = conn.execute("SELECT video_id, channel_id, channel, own FROM at_videos WHERE platform='youtube' ORDER BY views DESC LIMIT ?",
                        (REREAD_TOP,)).fetchall()
    info = {r[0]: r[1:] for r in rows}
    ids = list(info)
    n = 0
    for i in range(0, len(ids), 50):
        if budget.left() < 3:
            return n
        data = yt.get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50]), "maxResults": "50"})
        for it in data.get("items", []):
            cid, ch, own = info[it["id"]]
            _save_videos(conn, [it], cid, ch, own)
            n += 1
    meta(conn, "yt_reread", datetime.now(KST).isoformat(timespec="seconds"))
    log(f"위 {REREAD_TOP}개 다시 읽기: {n}개")
    return n


def run_youtube(conn=None, daily=DAILY_UNITS):
    own_conn = conn is None
    conn = conn or sqlite3.connect(DB, timeout=60)
    ensure(conn)
    yt = YT(conn, bucket="alltime")
    budget = Budget(conn, daily)
    start = _units_today(conn)[1]
    done_now = 0
    try:
        sync_tracked(conn)
        if budget.left() < 3:
            log(f"YouTube: 오늘 몫 없음(이 일 {start}/{daily}단위 · 전체 {_units_today(conn)[0]}/{STOP_TOTAL})")
            return
        try:  # 놓친 큰 영상(12/14 · 총괄 · 사용자 지적) → 바로 넣기 · 큰 채널은 깊게 읽기
            recall_pull(conn, yt, budget)
        except QuotaExceeded:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"놓친 큰 영상 넣기 실패(나머지는 계속): {scrub(e)[:120]}")
        # 추적 채널을 다 읽은 뒤에 넓은 목록을 만듦(첫판은 추적 채널 먼저)
        if not conn.execute("SELECT 1 FROM at_channels WHERE platform='youtube' AND prio<=1 AND done=0 LIMIT 1").fetchone():
            build_wide(conn, yt, budget)
        t0, d0 = time.time(), datetime.now(KST).date()
        for row in conn.execute("""SELECT channel_id, title, uploads, page_token, own FROM at_channels
                                   WHERE platform='youtube' AND done=0 ORDER BY prio, total_views DESC, rowid""").fetchall():
            if time.time() - t0 > RUN_MAX_S or datetime.now(KST).date() != d0:  # 맥이 잠들어 며칠을 끌지 않게(12/14) · 쪽 위치는 저장돼 있어 다음 날 이어서
                log("YouTube: 너무 오래 걸려(맥 잠듦 · 느린 인터넷) 남은 채널은 다음 회차에")
                break
            try:
                if not _read_channel(conn, yt, budget, row):
                    break
                done_now += 1
            except QuotaExceeded:
                break
            except Exception as e:  # 한 채널이 실패해도 다음 채널
                conn.execute("UPDATE at_channels SET error=?, last_at=? WHERE platform='youtube' AND channel_id=?",
                             (scrub(e)[:200], datetime.now(KST).isoformat(timespec="seconds"), row[0]))
                conn.commit()
                if "quotaExceeded" in scrub(e) or "HTTP 403" in scrub(e):
                    log("YouTube: 할당량 막힘 → 오늘은 멈춤")
                    break
        reread_top(conn, yt, budget)
    finally:
        used = _units_today(conn)[1] - start
        p = progress(conn)["youtube"]
        log(f"YouTube: 이번에 {used}단위 · 채널 {done_now}곳 끝 · 전체 {p['channels_done']}/{p['channels_total']}곳 "
            f"({p['pct']}%) · 영상 {p['videos']}개")
        yt.write_log("(전체 기간 모으기)")
        if own_conn:
            conn.close()


# ------------------------------------------------------------------ TikTok (yt-dlp 정보만 · 하루 TT_DAILY 계정 · 계정 사이 쉼)
TT_DAILY = 30
TT_LIST_MAX = 1500      # 계정 하나에서 읽는 영상 최대(2024-01-01 보다 옛것이 나오면 거기서 멈춤)
TT_PAUSE = (8, 14)
TT_STOP_AFTER = 2       # 연달아 막히면(429 · 캡차 · 로그인) 그날은 멈춤 · 우회하지 않음
SINCE_TS = 1704067200   # 2024-01-01 00:00 UTC
DONE_ERRORS = ("private", "novideo")


def _today_kst():
    return datetime.now(KST).strftime("%Y-%m-%d")


def _day_count(conn, plat):
    return int(meta(conn, f"{plat}_day_{_today_kst()}") or 0)


def _day_add(conn, plat):
    meta(conn, f"{plat}_day_{_today_kst()}", _day_count(conn, plat) + 1)


def sync_accounts(conn, plat):
    """추적 계정(우리 팀 prio 0 · 추적 1) + TikTok 넓게 모음 계정(prio 2) → at_channels"""
    now = datetime.now(KST).isoformat(timespec="seconds")
    if plat == "tiktok":
        import tiktok
        rows = [(h.lstrip("@").lower(), 0 if own else 1, own) for h, _e, own in tiktok.accounts()]
        try:
            rows += [(h.lstrip("@").lower(), 2, False) for (h,) in conn.execute("SELECT handle FROM tt_wide_acc WHERE active=1")]
        except sqlite3.Error:
            pass
    else:
        import instagram
        rows = [(h.lower(), 0 if own else 1, own) for h, _e, own in instagram.accounts()]
    for h, prio, own in rows:
        if not re.fullmatch(r"[A-Za-z0-9._]{1,40}", h):
            continue
        conn.execute("""INSERT INTO at_channels (platform, channel_id, title, source, prio, own, added_at) VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(platform, channel_id) DO UPDATE SET prio=MIN(prio, excluded.prio), own=MAX(own, excluded.own)""",
                     (plat, h, h, "tracked" if prio <= 1 else "wide", prio, int(bool(own)), now))
    conn.commit()


def _tt_list(handle, pinned_retry=True):
    """yt-dlp 평평한 목록을 줄마다(-j) 받음 · 2024-01-01 보다 옛 영상이 나오면 yt-dlp 가 멈춤(종료 코드 101 = 정상 멈춤).
    맨 앞 고정 영상이 옛것이라 바로 멈추면(10개 미만) 한 번만 '건너뛰기' 방식(멈추지 않음 · 최대 600개)으로 다시 읽음."""
    filt = ["--break-match-filters", f"timestamp>={SINCE_TS}", "--playlist-end", str(TT_LIST_MAX)] if pinned_retry else \
           ["--match-filters", f"timestamp>={SINCE_TS}", "--playlist-end", "600"]
    cmd = ["/opt/homebrew/bin/yt-dlp", "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--flat-playlist",
           *filt, "-j", "--no-warnings", "--", f"https://www.tiktok.com/@{handle}"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise RuntimeError("시간 초과(막힘으로 봄)") from None
    ents = []
    for ln in (r.stdout or "").splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("id"):
            ents.append(e)
    if r.returncode not in (0, 101) and not ents:
        err = (r.stderr or "").strip().splitlines()
        raise RuntimeError((err[-1] if err else f"yt-dlp 종료 코드 {r.returncode}")[:200])
    if r.returncode == 101 and len(ents) < 10 and pinned_retry:
        time.sleep(5)
        more = _tt_list(handle, pinned_retry=False)
        return more if len(more) > len(ents) else ents
    if not ents and r.returncode == 0:
        raise RuntimeError("빈 결과")
    return ents


def run_tiktok(conn, daily=TT_DAILY):
    import random
    import tiktok
    sync_accounts(conn, "tiktok")
    left = daily - _day_count(conn, "tiktok")
    if left <= 0:
        return 0
    rows = conn.execute("""SELECT channel_id, own FROM at_channels WHERE platform='tiktok' AND done=0
                           ORDER BY prio, rowid LIMIT ?""", (left,)).fetchall()
    fails = ok = 0
    for i, (h, own) in enumerate(rows):
        if i:
            time.sleep(random.uniform(*TT_PAUSE))
        now = datetime.now(KST).isoformat(timespec="seconds")
        try:
            ents = _tt_list(h)
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:200]
            kind = tiktok.kind_of(msg)
            _day_add(conn, "tiktok")
            if kind in DONE_ERRORS:
                conn.execute("UPDATE at_channels SET done=1, error=?, last_at=? WHERE platform='tiktok' AND channel_id=?", (msg, now, h))
                conn.commit()
                continue
            conn.execute("UPDATE at_channels SET error=?, last_at=? WHERE platform='tiktok' AND channel_id=?", (msg, now, h))
            conn.commit()
            fails += 1
            if kind == "ratelimit" or fails >= TT_STOP_AFTER or re.search(r"captcha|login|403|verify", msg, re.I):
                log(f"TikTok: 막힘({kind}) → 오늘은 멈춤(우회 안 함)")
                break
            continue
        fails = 0
        name = next((e.get("channel") or e.get("uploader") for e in ents if e.get("channel") or e.get("uploader")), None) or h
        for e in ents:
            ts = e.get("timestamp")
            if not ts or ts < SINCE_TS:
                continue
            pub = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            title = (e.get("title") or e.get("description") or "")[:300]
            tags = re.findall(r"#([^\s#]+)", e.get("description") or title)[:20]
            cands = tiktok.cover_cands(e)
            ag = genre_rule(None, title, tags)
            conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, duration_s,
                    views, likes, comments, tags, anime_game, ag_src, own, read_at)
                    VALUES ('tiktok',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(platform, video_id) DO UPDATE SET views=excluded.views, likes=excluded.likes, comments=excluded.comments,
                    thumb=excluded.thumb, title=excluded.title, read_at=excluded.read_at, own=excluded.own""",
                         (str(e["id"]), h, name, title, f"https://www.tiktok.com/@{h}/video/{e['id']}", cands[0] if cands else None, pub,
                          _int(e.get("duration")), _int(e.get("view_count")), _int(e.get("like_count")), _int(e.get("comment_count")),
                          json.dumps(tags, ensure_ascii=False), ag, "rule" if ag else None, int(own or 0), now))
        n = conn.execute("SELECT COUNT(*) FROM at_videos WHERE platform='tiktok' AND channel_id=?", (h,)).fetchone()[0]
        conn.execute("UPDATE at_channels SET done=1, n_videos=?, title=?, error=NULL, last_at=? WHERE platform='tiktok' AND channel_id=?",
                     (n, name, now, h))
        conn.commit()
        _day_add(conn, "tiktok")
        ok += 1
    p = progress(conn)["tiktok"]
    log(f"TikTok: 이번에 {ok}계정 · 전체 {p['channels_done']}/{p['channels_total']}곳({p['pct']}%) · 영상 {p['videos']}개")
    return ok


# ------------------------------------------------------------------ Instagram (business_discovery 쪽 넘기기 · 하루 IG_DAILY 계정)
IG_DAILY = 10            # 12/14 총괄: 12/16 다시 시작 · 하루 10계정(살살 모드 끝난 뒤 · Graph 시간당 80 안 · IG_RUN_CALLS 로 회차마다 쉼)
IG_PAGE = 50
IG_PAGES_MAX = 20       # 계정 하나 최대 1,000게시물
IG_RUN_CALLS = 60       # 한 번 돌 때 호출 상한(Meta 시간당 한도를 정기 수집과 나눠 씀 · 남은 쪽은 다음 회차에 이어서)


def run_instagram(conn, daily=IG_DAILY):
    import instagram
    if instagram.paused():  # 12/14 총괄: Meta 계정 확인 전 쉬는 중
        log("Instagram: " + instagram.PAUSE_NOTE)
        return 0
    sync_accounts(conn, "instagram")
    left = daily - _day_count(conn, "instagram")
    if left <= 0:
        return 0
    env = instagram._env()
    if not env.get("IG_PAGE_TOKEN") or not env.get("IG_USER_ID"):
        log("Instagram: 열쇠가 없어 건너뜀")
        return 0
    rows = conn.execute("""SELECT channel_id, own, page_token FROM at_channels WHERE platform='instagram' AND done=0
                           ORDER BY prio, rowid LIMIT ?""", (left,)).fetchall()
    ok = calls = 0
    for h, own, token in rows:
        now = datetime.now(KST).isoformat(timespec="seconds")
        if not instagram.NAME_RE.fullmatch(h):
            continue
        if calls >= IG_RUN_CALLS:
            break
        finished, err = False, None
        try:
            for _ in range(IG_PAGES_MAX):
                if calls >= IG_RUN_CALLS:
                    break
                calls += 1
                media = f"media.limit({IG_PAGE})" + (f".after({token})" if token else "")
                fields = (f"business_discovery.username({h}){{username,name,{media}{{id,caption,timestamp,like_count,comments_count,"
                          "media_type,permalink,view_count,thumbnail_url,media_url}}")
                d, usage = instagram._get(env["IG_USER_ID"], {"fields": fields, "access_token": env["IG_PAGE_TOKEN"]})
                b = d.get("business_discovery") or {}
                md = b.get("media") or {}
                items = md.get("data") or []
                oldest = "9999"
                for m in items:
                    pub = (m.get("timestamp") or "")[:19]
                    oldest = min(oldest, pub or "9999")
                    if not pub or pub + "Z" < SINCE:
                        continue
                    cap = (m.get("caption") or "")[:300]
                    tags = re.findall(r"#([^\s#]+)", cap)[:20]
                    ag = genre_rule(None, cap, tags)
                    code = _ig_code(m.get("permalink"))
                    conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published,
                            views, likes, comments, tags, anime_game, ag_src, own, read_at, code, src)
                            VALUES ('instagram',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'graph')
                            ON CONFLICT(platform, video_id) DO UPDATE SET views=excluded.views, likes=excluded.likes,
                            comments=excluded.comments, thumb=excluded.thumb, read_at=excluded.read_at, own=excluded.own, code=excluded.code""",
                                 (str(m.get("id")), h, b.get("name") or h, cap, m.get("permalink"), instagram.thumb_of(m), pub + "Z",
                                  _int(m.get("view_count")), _int(m.get("like_count")), _int(m.get("comments_count")),
                                  json.dumps(tags, ensure_ascii=False), ag, "rule" if ag else None, int(own or 0), now, code))
                    if code:  # 릴스 화면에서 먼저 받은 줄(id = 코드)이 있으면 재생수만 옮기고 지움
                        old_r = conn.execute("SELECT views_ext FROM at_videos WHERE platform='instagram' AND video_id=?", (code,)).fetchone()
                        if old_r:
                            conn.execute("UPDATE at_videos SET views_ext=MAX(COALESCE(views_ext,0), COALESCE(?,0)) WHERE platform='instagram' AND video_id=?",
                                         (old_r[0], str(m.get("id"))))
                            conn.execute("DELETE FROM at_videos WHERE platform='instagram' AND video_id=?", (code,))
                token = ((md.get("paging") or {}).get("cursors") or {}).get("after")
                conn.execute("UPDATE at_channels SET page_token=?, title=?, last_at=? WHERE platform='instagram' AND channel_id=?",
                             (token, b.get("name") or h, now, h))
                conn.commit()
                if not items or not token or oldest + "Z" < SINCE:
                    finished = True
                    break
                if usage >= instagram.USAGE_STOP:
                    err = f"사용률 {usage}%"
                    break
                time.sleep(instagram.PAUSE)
        except instagram.NotPro as e:
            finished, err = True, str(e)[:200]
        except Exception as e:  # noqa: BLE001
            err = instagram.scrub(e)[:200]
        n = conn.execute("SELECT COUNT(*) FROM at_videos WHERE platform='instagram' AND channel_id=?", (h,)).fetchone()[0]
        conn.execute("UPDATE at_channels SET done=?, n_videos=?, error=?, last_at=?, page_token=CASE WHEN ? THEN NULL ELSE page_token END "
                     "WHERE platform='instagram' AND channel_id=?", (int(finished), n, err, now, int(finished), h))
        conn.commit()
        if finished:
            _day_add(conn, "instagram")  # 하루 20계정 = 끝까지 읽은 계정 수(쪽 상한으로 멈춘 계정은 다음 회차에 이어서)
        ok += int(finished)
        if err and ("한도" in err or "사용률" in err or "만료" in err or "연결" in err or "access blocked" in err or "쉬는 중" in err):
            log(f"Instagram: {err} → 이번 회차는 멈춤(다음 회차에 이어서)")
            break
        time.sleep(instagram.PAUSE)
    p = progress(conn)["instagram"]
    log(f"Instagram: 이번에 {ok}계정 끝 · 전체 {p['channels_done']}/{p['channels_total']}곳({p['pct']}%) · 게시물 {p['videos']}개")
    return ok


# ------------------------------------------------------------------ 장르: 애매한 것만 claude -p
def _ask_ai(lines):  # 줄 = "[채널] 제목 · #태그"
    items = "\n".join(json.dumps({"i": i, "t": t[:800]}, ensure_ascii=False) for i, t in enumerate(lines))
    with tempfile.TemporaryDirectory() as tmp:  # 빈 폴더에서(상위 CLAUDE.md 를 읽지 않게)
        r = subprocess.run([CLAUDE, "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config",
                            "--no-session-persistence", "--output-format", "json"],
                           input=AI_PROMPT.replace("{items}", items), capture_output=True, text=True, timeout=300, cwd=tmp)
    if r.returncode:
        raise RuntimeError(f"claude 종료 코드 {r.returncode}")
    res = json.loads(r.stdout)
    if res.get("is_error"):
        raise RuntimeError("claude 오류")
    text, dec = res.get("result", ""), json.JSONDecoder()
    for m in re.finditer(r"\[", text):
        try:
            arr, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(arr, list):
            out = {}
            for x in arr:
                if isinstance(x, dict) and isinstance(x.get("ag"), bool):
                    try:
                        i = int(x.get("i"))
                    except (TypeError, ValueError):
                        continue
                    if 0 <= i < len(lines):
                        out[i] = x["ag"]
            return out
    raise ValueError("claude 결과에서 JSON 을 찾지 못했어요.")


AI_CH_MAX = 150   # 하루에 AI 로 묻는 채널 수(처음 · 넓은 목록이 생긴 날만 많음)
AI_CH_BATCH = 20


def classify(conn, max_ai=AI_CH_MAX):
    """장르를 채널 단위로 정하고 영상에 내려 줌(12/8 · 영상마다 AI 는 실사 채널을 잘못 넣어서 바꿈):
    ① 채널의 강한 신호(분류 20 · 게임 · 애니 말) 비율 50% 이상 → 애니·게임 채널(rule)
    ② 아니면 채널 이름 + 위 영상 제목 6개 + 분류 1 비율을 맥 claude -p 에 한 번 묻고 기억(ai · 하루 max_ai 채널)
    ③ 영상: 강한 신호가 있거나 채널이 애니·게임이면 1 · 채널이 아니면 0 · 채널을 아직 못 정했으면 강한 신호만(없으면 null)"""
    ensure(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(at_channels)")}
    if "ag_chan" not in cols:
        conn.execute("ALTER TABLE at_channels ADD COLUMN ag_chan INTEGER")
        conn.execute("ALTER TABLE at_channels ADD COLUMN ag_chan_src TEXT")
    stats = {}
    for plat, cid, ch, cat, ag, title, views in conn.execute(
            "SELECT platform, channel_id, channel, category, ag_src, title, COALESCE(views, likes, 0) FROM at_videos"):
        st = stats.setdefault((plat, cid), {"n": 0, "strong": 0, "c1": 0, "name": ch, "top": []})
        st["n"] += 1
        st["strong"] += 1 if ag == "rule" else 0  # genre_rule 결과(분류 20 · 말)
        st["c1"] += 1 if str(cat or "") == "1" else 0
        st["top"].append((views or 0, title or ""))
    chan, shares = {}, {}
    for r in conn.execute("SELECT platform, channel_id, ag_chan, ag_chan_src, ag_share FROM at_channels"):
        chan[(r[0], r[1])] = (r[2], r[3])
        shares[(r[0], r[1])] = r[4]
    ask = []
    for key, st in stats.items():  # 12/18: 바뀐 채널만 쓰기(쓰기 잠금을 짧게 · 총괄)
        share = round(st["strong"] / st["n"], 3) if st["n"] else 0
        cur, src = chan.get(key, (None, None))
        if share >= 0.5:
            if cur != 1 or src != "rule":
                conn.execute("UPDATE at_channels SET ag_chan=1, ag_chan_src='rule', ag_share=? WHERE platform=? AND channel_id=?",
                             (share, *key))
                chan[key] = (1, "rule")
        elif src != "ai":
            ask.append((max(v for v, _ in st["top"]), key))
        if shares.get(key) != share:
            conn.execute("UPDATE at_channels SET ag_share=? WHERE platform=? AND channel_id=?", (share, *key))
    conn.commit()
    ask = [k for _v, k in sorted(ask, reverse=True)[:max_ai]]
    asked = 0
    if ask and Path(CLAUDE).exists():
        for i in range(0, len(ask), AI_CH_BATCH):
            part = ask[i:i + AI_CH_BATCH]
            lines = []
            for key in part:
                st = stats[key]
                tops = [t[:70] for _v, t in sorted(st["top"], reverse=True)[:6]]
                lines.append(json.dumps({"c": (st["name"] or "")[:40], "titles": tops,
                                         "film_animation_category_share": round(st["c1"] / st["n"], 2)}, ensure_ascii=False))
            try:
                got = _ask_ai(lines)
            except Exception as e:  # noqa: BLE001 — 실패해도 다음 실행 때 다시
                log(f"장르 AI 실패({type(e).__name__}) · 다음 실행 때 다시")
                break
            for j, key in enumerate(part):
                if j in got:
                    conn.execute("UPDATE at_channels SET ag_chan=?, ag_chan_src='ai' WHERE platform=? AND channel_id=?", (int(got[j]), *key))
                    chan[key] = (int(got[j]), "ai")
                    asked += 1
            conn.commit()
    # 영상에 내려 주기(강한 신호 = ag_src 'rule' 은 그대로 1)
    # 12/18 총괄: 색인(platform, channel_id) + 값이 다른 줄만 고침 + 200채널마다 커밋(쓰기 잠금 수 초 이하 · 서버 '맥이 잠들어' 오류 원인)
    conn.execute("CREATE INDEX IF NOT EXISTS at_videos_chan ON at_videos (platform, channel_id)")
    ch_n = 0
    for i, key in enumerate(stats):
        cur = chan.get(key, (None, None))[0]
        if cur == 1:
            ch_n += conn.execute("""UPDATE at_videos SET anime_game=1, ag_src='channel' WHERE platform=? AND channel_id=? AND COALESCE(ag_src,'')!='rule'
                                    AND (anime_game IS NOT 1 OR ag_src IS NOT 'channel')""", key).rowcount
        elif cur == 0:
            ch_n += conn.execute("""UPDATE at_videos SET anime_game=0, ag_src='none' WHERE platform=? AND channel_id=? AND COALESCE(ag_src,'')!='rule'
                                    AND (anime_game IS NOT 0 OR ag_src IS NOT 'none')""", key).rowcount
        else:
            ch_n += conn.execute("""UPDATE at_videos SET anime_game=NULL, ag_src=NULL WHERE platform=? AND channel_id=? AND COALESCE(ag_src,'')!='rule'
                                    AND (anime_game IS NOT NULL OR ag_src IS NOT NULL)""", key).rowcount
        if i % 200 == 199:
            conn.commit()
    conn.commit()
    cnt = dict(conn.execute("SELECT COALESCE(ag_src,'-'), COUNT(*) FROM at_videos WHERE COALESCE(ag_src,'')!='rule' GROUP BY 1").fetchall())
    n1, n0, nn = cnt.get("channel", 0), cnt.get("none", 0), cnt.get("-", 0)
    left = sum(1 for k in stats if chan.get(k, (None,))[0] is None)
    log(f"장르: 채널 AI {asked}/{len(ask)}곳 · 아직 못 정한 채널 {left}곳 · 영상 애니·게임(채널) {n1} · 아님 {n0} · 모름 {nn} · 이번에 바뀐 영상 {ch_n}")
    return asked


def regenre(conn):
    """장르 규칙을 바꾼 뒤: 모든 영상 줄의 anime_game 을 다시 규칙으로(채널 판정은 classify 가 다시 내려 줌)"""
    rows = conn.execute("SELECT platform, video_id, category, title, tags FROM at_videos").fetchall()
    for plat, vid, cat, t, tags in rows:
        try:
            tg = json.loads(tags or "[]")
        except ValueError:
            tg = []
        ag = genre_rule(cat, t, tg)
        conn.execute("UPDATE at_videos SET anime_game=?, ag_src=? WHERE platform=? AND video_id=?", (ag, "rule" if ag else None, plat, vid))
    conn.commit()
    return len(rows)


def sync_from_daily(conn):
    """매일 수집(videos · video_daily)이 이미 읽은 2024년 이후 추적 채널 영상 → at_videos(0단위 · 새 영상 · 더 새 조회수)"""
    rows = conn.execute("""SELECT v.video_id, v.channel_id, c.title, v.title, v.published, v.duration_s, v.tags, v.category, v.thumb,
            d.views, d.likes, d.comments, c.own, d.at
            FROM videos v JOIN channels c ON c.channel_id=v.channel_id
            JOIN video_daily d ON d.video_id=v.video_id AND d.date=(SELECT MAX(date) FROM video_daily x WHERE x.video_id=v.video_id)
            WHERE v.published >= ? AND COALESCE(v.live,0)=0""", (SINCE,)).fetchall()
    n = 0
    for vid, cid, ch, title, pub, dur, tags, cat, thumb, views, likes, comments, own, at in rows:
        try:
            tg = json.loads(tags or "[]")
        except ValueError:
            tg = []
        cur = conn.execute("SELECT read_at FROM at_videos WHERE platform='youtube' AND video_id=?", (vid,)).fetchone()
        if cur and (cur[0] or "") >= (at or ""):
            continue
        ag = genre_rule(cat, title, tg)
        conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, duration_s,
                views, likes, comments, category, tags, anime_game, ag_src, own, read_at)
                VALUES ('youtube',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(platform, video_id) DO UPDATE SET views=excluded.views, likes=excluded.likes, comments=excluded.comments,
                title=excluded.title, read_at=excluded.read_at, own=excluded.own""",
                     (vid, cid, ch, title, f"https://www.youtube.com/watch?v={vid}", thumb, pub, dur, views, likes, comments, cat,
                      json.dumps(tg[:20], ensure_ascii=False), ag, "rule" if ag else None, int(own or 0), at))
        n += 1
    conn.commit()
    return n


# ------------------------------------------------------------------ 바깥에서 받는 것(12/8 · 다섯 플랫폼 계획)
def _ensure_chan(conn, plat, cid, title, source, own=0):
    """at_videos 에 들어온 채널을 at_channels 에도(장르 판정 기억용 · prio 3 · 깊게 읽기 목록은 아님)"""
    conn.execute("""INSERT INTO at_channels (platform, channel_id, title, source, prio, done, own, added_at) VALUES (?,?,?,?,3,1,?,?)
                    ON CONFLICT(platform, channel_id) DO NOTHING""", (plat, cid, title, source, int(own), datetime.now(KST).isoformat(timespec="seconds")))


def _tt_own():
    try:
        import tiktok
        return {h.lstrip("@").lower() for h, _e, own in tiktok.accounts() if own}
    except Exception:  # noqa: BLE001
        return set()


INGEST_DAILY_MAX = 5000


def ingest_tt(conn, items, src):
    """비서 2 가 내장 브라우저로 읽은 TikTok 줄(프로필 '인기' 탭 · 애니·게임 태그 쪽 위 영상) → at_videos(tiktok)
    줄 = {id, author, desc, create?, views, likes?, comments?, shares?, cover?} · 올린 시각은 create, 없으면 영상 번호 >> 32
    · 2024 이전은 버림 · 숫자는 더 큰 쪽을 남김(다시 읽으면 늘어남). 반환 받은 수."""
    ensure(conn)
    own = _tt_own()
    now = datetime.now(KST).isoformat(timespec="seconds")
    src = src if src in ("popular", "tag", "recall", "double_check") else "ingest"
    day_key = f"tt_ingest_{now[:10]}"
    used = int(meta(conn, day_key) or 0)
    n = 0
    for it in items[:500]:
        if used + n >= INGEST_DAILY_MAX:  # 하루 받을 줄 상한(12/8 보안 점검)
            log(f"TikTok 받기: 오늘 상한 {INGEST_DAILY_MAX}줄에 닿음")
            break
        if not isinstance(it, dict):
            continue
        vid, author = str(it.get("id") or ""), str(it.get("author") or "").lstrip("@").lower()
        if not re.fullmatch(r"[0-9]{8,25}", vid) or not re.fullmatch(r"[a-z0-9._]{1,40}", author):
            continue
        ct = _int(it.get("create")) or (int(vid) >> 32)
        if not ct or ct < SINCE_TS or ct > 4.1e9:
            continue
        pub = datetime.fromtimestamp(ct, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        desc = " ".join(str(it.get("desc") or "").split())[:300]
        tags = re.findall(r"#([^\s#]+)", desc)[:20]
        cover = it.get("cover") if isinstance(it.get("cover"), str) and it["cover"].startswith("https://") and len(it["cover"]) < 2000 else None
        v, lk, cm = _int(it.get("views")), _int(it.get("likes")), _int(it.get("comments"))
        ag = genre_rule(None, desc, tags)
        conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, views, likes, comments,
                tags, anime_game, ag_src, own, read_at, src) VALUES ('tiktok',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(platform, video_id) DO UPDATE SET views=MAX(COALESCE(at_videos.views,0), COALESCE(excluded.views,0)),
                likes=MAX(COALESCE(at_videos.likes,0), COALESCE(excluded.likes,0)), comments=MAX(COALESCE(at_videos.comments,0), COALESCE(excluded.comments,0)),
                thumb=COALESCE(excluded.thumb, at_videos.thumb), title=CASE WHEN COALESCE(at_videos.title,'')='' THEN excluded.title ELSE at_videos.title END,
                read_at=excluded.read_at""",
                     (vid, author, author, desc, f"https://www.tiktok.com/@{author}/video/{vid}", cover, pub, v, lk, cm,
                      json.dumps(tags, ensure_ascii=False), ag, "rule" if ag else None, int(author in own), now, src))
        _ensure_chan(conn, "tiktok", author, author, "ingest", author in own)
        n += 1
    conn.commit()
    if n:
        meta(conn, day_key, used + n)
        log(f"TikTok 받기({src}): {n}개")
    return n


IG_CODE_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9._]+/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]{5,40})")


def _ig_code(url):
    m = IG_CODE_RE.search(url or "")
    return m.group(1) if m else None


def _utc(x):
    """ISO(시간대 있으면 UTC 로 · 없으면 그대로 UTC 로 봄) → 'YYYY-MM-DDTHH:MM:SS' 또는 ''"""
    try:
        d = datetime.fromisoformat(str(x or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return ""
    if d.tzinfo:
        d = d.astimezone(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S") if 2000 < d.year < 2100 else ""


def read_ig_reels(conn):
    """비서 2 가 부계정으로 읽은 릴스 '▶ 재생수' 파일(market_ext/alltime_ig_reels_*.json) → at_videos(instagram).views_ext
    파일 = {accounts:[{username, read_at, reached_2024, stop, rows:[{shortcode, url, views, views_text, posted, cover}]}]}
    · Graph API 로 이미 읽은 게시물(같은 코드)이면 재생수만 붙이고, 없으면 새 줄(id = 코드). 파일은 바뀐 것만 다시 읽음."""
    ensure(conn)
    n = 0
    for f in sorted((ROOT / "market_ext").glob("alltime_ig_reels_*.json")):
        try:
            st = f.stat()
        except OSError:
            continue
        key = f"igreels_{f.name}"
        if meta(conn, key) == str(int(st.st_mtime)) or st.st_size > 30 * 1024 * 1024:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        now = datetime.now(KST).isoformat(timespec="seconds")
        for acc in (d.get("accounts") or []) if isinstance(d, dict) else []:
            if not isinstance(acc, dict):
                continue
            user = str(acc.get("username") or "").lstrip("@").lower()
            if not re.fullmatch(r"[a-z0-9._]{1,30}", user):
                continue
            own = bool(conn.execute("SELECT own FROM at_channels WHERE platform='instagram' AND channel_id=? AND own=1", (user,)).fetchone())
            rows_ = acc.get("rows") if isinstance(acc.get("rows"), list) else []
            for r in rows_[:2000]:
                if not isinstance(r, dict):
                    continue
                code = str(r.get("shortcode") or "") or _ig_code(r.get("url"))
                if not code or not re.fullmatch(r"[A-Za-z0-9_-]{5,40}", code):
                    continue
                views = _int(r.get("views"))
                pub = _utc(r.get("posted"))  # "2025-05-13T04:38+09:00" 같은 시간대 포함 → UTC "…:SS"(끝 Z 없이 · 아래에서 붙임)
                cover = r.get("cover") if isinstance(r.get("cover"), str) and r["cover"].startswith("https://") and len(r["cover"]) < 3000 else None
                row = conn.execute("SELECT video_id FROM at_videos WHERE platform='instagram' AND (code=? OR video_id=?)", (code, code)).fetchone()
                if row:
                    conn.execute("UPDATE at_videos SET views_ext=MAX(COALESCE(views_ext,0), COALESCE(?,0)), thumb=COALESCE(thumb, ?) "
                                 "WHERE platform='instagram' AND video_id=?", (views, cover, row[0]))
                elif pub and pub + "Z" >= SINCE or not pub:
                    if pub and len(pub) >= 10 and pub + "Z" < SINCE:
                        continue
                    conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, views_ext,
                            anime_game, own, read_at, code, src) VALUES ('instagram',?,?,?,?,?,?,?,?,NULL,?,?,?,'reels')""",
                                 (code, user, user, "", f"https://www.instagram.com/reel/{code}/", cover,
                                  (pub + "Z") if len(pub) >= 10 else None, views, int(own), now, code))
                    _ensure_chan(conn, "instagram", user, user, "reels", own)
                n += 1
        conn.commit()
        meta(conn, key, int(st.st_mtime))
    if n:
        log(f"IG 릴스 재생수 받기: {n}줄")
    return n


RUN_MAX_S = 2 * 3600  # 전체 기간 YouTube 한 회차 시간 상한(맥 잠든 시간 포함)
EXT_THUMB_MAX = 800  # 한 회차에 받을 바깥 표지 수(4개씩 동시에 · 보기 사본 30분 회차 안에 끝나게)
EXT_THUMB_GAP = 0.3  # 바깥 표지는 한 장씩 · 장 사이 0.3~0.6초(12/15 · 총괄 · 몰림 줄이기)
EXT_THUMB_SECS = 480  # 한 회차 표지 받기 시간 상한(초)


def save_ext_thumbs(conn, limit=EXT_THUMB_MAX):
    """비서 2 가 넘긴 TikTok(받기) · IG 릴스 줄의 표지를 바로 우리 사본(thumbs/)으로 받아 둠(서명 주소가 며칠 뒤 만료 · 12/8 총괄)
    · 순위 안에 드는지와 상관없이 모두 · 읽은 지 3일 안 · 이미 받은 것은 건너뜀. 반환 새로 받은 수."""
    import thumbs
    ensure(conn)
    fresh = (datetime.now(KST) - timedelta(days=3)).isoformat()
    rows = conn.execute("""SELECT platform, video_id, thumb FROM at_videos WHERE platform IN ('tiktok','instagram')
            AND thumb IS NOT NULL AND thumb_local IS NULL AND read_at >= ? ORDER BY COALESCE(views, views_ext, 0) DESC""",
                        (fresh,)).fetchall()
    # 못 받은 표지는 하루 한 번만 다시(12/15 · 같은 151장을 30분마다 헛받던 몰림 줄이기)
    conn.execute("CREATE TABLE IF NOT EXISTS at_thumb_try (platform TEXT, video_id TEXT, day TEXT, PRIMARY KEY(platform, video_id))")
    day = datetime.now(KST).strftime("%Y-%m-%d")
    tried = {(p, v) for p, v in conn.execute("SELECT platform, video_id FROM at_thumb_try WHERE day=?", (day,))}
    rows = [r for r in rows if (r[0], str(r[1])) not in tried]
    jobs = [("tt" if p == "tiktok" else "ig", v, t) for p, v, t in rows]
    if not jobs:
        return 0
    got, t0, asked = {}, time.time(), []
    for i in range(0, min(len(jobs), limit), 100):  # 100장씩 · 8분 넘으면 남은 것은 다음 회차(인터넷이 느릴 때 30분 회차를 넘기지 않게)
        if time.time() - t0 > EXT_THUMB_SECS:
            break
        part = jobs[i:i + 100]
        got.update(thumbs.fetch_many(part, limit=100, gap=EXT_THUMB_GAP))  # 한 장씩 · 장 사이 0.3~0.6초(12/15)
        asked += part
    for p, v, _t in rows:
        r = got.get(str(v))
        if r:
            conn.execute("UPDATE at_videos SET thumb_local=? WHERE platform=? AND video_id=?", (r, p, v))
    for k, v, _t in asked:
        if str(v) not in got:
            conn.execute("INSERT OR REPLACE INTO at_thumb_try VALUES (?,?,?)", ("tiktok" if k == "tt" else "instagram", str(v), day))
    conn.commit()
    log(f"바깥 표지 사본: {len(got)}/{len(rows)}장 · 오늘 다시 안 받음 {len(tried) + len(asked) - len(got)}장")
    return len(got)


def pull_ext():
    """보기 사본 30분 회차 앞(snapshot_deploy.py): 새 릴스 파일 읽기 + 바깥 표지 받기 · 새것이 있으면 alltime_export.json 다시 만듦"""
    conn = sqlite3.connect(DB, timeout=60)
    try:
        ensure(conn)
        n = read_ig_reels(conn)
        m = save_ext_thumbs(conn)
        if n or m:
            classify(conn, max_ai=0)  # 30분 회차에서는 규칙만(채널 AI 는 매일 수집 · done-alltime 때)
            log(f"밖으로: {export(conn)}")
        return n + m
    finally:
        conn.close()


def merge_monthly_archive(conn):
    """월별 인기 영상 지난달 애니(_ganim) · 게임(_g20) TOP 100 묶음(youtube_monthly/plain/archive · 매일 10:10 덮어씀 · 읽기만)
    → at_videos(youtube · anime_game=1) · 채널은 at_channels prio 3(넓은 목록을 만들 때 깊게 읽기로 올라감) · 0단위."""
    ensure(conn)
    d = ROOT / "youtube_monthly" / "plain" / "archive"
    if not d.is_dir():
        return 0
    try:
        idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
        if isinstance(idx, dict) and isinstance(idx.get("deep"), dict):
            meta(conn, "yt_archive_deep", json.dumps(idx["deep"]))
    except (OSError, ValueError):
        pass
    n = 0
    now = datetime.now(KST).isoformat(timespec="seconds")
    for f in sorted(list(d.glob("*_ganim.json")) + list(d.glob("*_g20.json"))):
        try:
            st = f.stat()
            if meta(conn, f"arch_{f.name}") == str(int(st.st_mtime)) or st.st_size > 20 * 1024 * 1024:
                continue
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for it in (j.get("items") or []) if isinstance(j, dict) else []:
            if not isinstance(it, dict):
                continue
            vid, cid = str(it.get("id") or ""), str(it.get("channelId") or "")
            pub = str(it.get("published") or "")
            th = it.get("thumb") if isinstance(it.get("thumb"), str) and it["thumb"].startswith("https://i.ytimg.com/") else None
            ttl = it.get("title") if isinstance(it.get("title"), str) else ""
            chn = it.get("channel") if isinstance(it.get("channel"), str) else ""
            if not re.fullmatch(r"[\w-]{11}", vid) or not re.fullmatch(r"UC[\w-]{22}", cid) or pub < SINCE[:10]:
                continue
            conn.execute("""INSERT INTO at_videos (platform, video_id, channel_id, channel, title, url, thumb, published, duration_s, views, likes,
                    comments, category, anime_game, ag_src, own, read_at, src) VALUES ('youtube',?,?,?,?,?,?,?,?,?,?,?,?,1,'rule',0,?,'monthly')
                    ON CONFLICT(platform, video_id) DO UPDATE SET views=MAX(COALESCE(at_videos.views,0), COALESCE(excluded.views,0)),
                    anime_game=1, ag_src='rule'""",
                         (vid, cid, chn[:200], ttl[:300], f"https://www.youtube.com/watch?v={vid}", th, pub[:25],
                          _int(it.get("duration")), _int(it.get("views")), _int(it.get("likes")), _int(it.get("comments")),
                          str(it.get("cat") or "") or None, now))
            _ensure_chan(conn, "youtube", cid, chn[:200], "archive")
            n += 1
        conn.commit()
        meta(conn, f"arch_{f.name}", int(st.st_mtime))
    if n:
        log(f"월별 애니·게임 묶음 합침: {n}줄")
    return n


# ------------------------------------------------------------------ 모은 정도 · 밖으로
def progress(conn):
    out = {}
    for plat in ("youtube", "tiktok", "instagram"):
        tot, done = conn.execute("SELECT COUNT(*), COALESCE(SUM(done),0) FROM at_channels WHERE platform=? AND prio<=2", (plat,)).fetchone()
        tr_tot, tr_done = conn.execute("SELECT COUNT(*), COALESCE(SUM(done),0) FROM at_channels WHERE platform=? AND prio<=1",
                                       (plat,)).fetchone()
        vids = conn.execute("SELECT COUNT(*) FROM at_videos WHERE platform=?", (plat,)).fetchone()[0]
        out[plat] = {"channels_total": tot, "channels_done": done, "tracked_total": tr_tot, "tracked_done": tr_done,
                     "videos": vids, "pct": round(100 * done / tot) if tot else 0,
                     "wide_built": bool(meta(conn, "yt_wide_built")) if plat == "youtube" else None}
    try:  # 월별 인기 영상 지난달 묶음(애니 · 게임 · 월별 세션 index.json deep{have, want, done})도 % 에 넣음
        deep = json.loads(meta(conn, "yt_archive_deep") or "null")
    except ValueError:
        deep = None
    y = out["youtube"]
    if isinstance(deep, dict) and (_int(deep.get("want")) or 0) > 0:
        hv = deep.get("have")
        hv = len(hv) if isinstance(hv, (dict, list)) else (_int(hv) or 0)  # 월별 세션 index: have 가 {키: …} 묶음일 수 있음
        want = _int(deep.get("want")) or 0
        have = min(hv, want)
        y["archive"] = {"have": have, "want": want, "done": bool(deep.get("done"))}
        y["pct"] = round(100 * (y["channels_done"] + have) / (y["channels_total"] + want)) if (y["channels_total"] + want) else 0
    ig = out["instagram"]
    ig["reels_views"] = conn.execute("SELECT COUNT(*) FROM at_videos WHERE platform='instagram' AND views_ext IS NOT NULL").fetchone()[0]
    return out


def _row(r):
    (plat, vid, cid, ch, title, url, thumb, thumb_local, pub, dur, views, likes, comments, cat, ag, own) = r
    x = {"platform": plat, "id": vid, "title": title, "url": url, "thumb": thumb, "thumb_local": thumb_local,
         "channel": ch, "channel_id": cid, "published": pub, "year": int(pub[:4]) if pub and pub[:4].isdigit() else None,
         "views": views, "likes": likes, "comments": comments, "duration": dur, "anime_game": None if ag is None else bool(ag),
         "own": bool(own)}
    if plat == "youtube":
        x["short"] = bool(dur) and dur <= 180
    return x


THUMB_PER_RUN = 150


def _local_thumbs(conn, plat, items):
    """TikTok · IG 줄의 표지: 이미 받은 파일이 있으면 그것 · 없으면 읽은 지 2일 안 주소로 받아 둠(서명 주소 만료 · 한 번에 THUMB_PER_RUN)"""
    import thumbs
    kind = "tt" if plat == "tiktok" else "ig"
    fresh = (datetime.now(KST) - timedelta(days=2)).isoformat()
    got = 0
    for x in items:
        r = thumbs.have(kind, x["id"])
        if not r and got < THUMB_PER_RUN and x.get("thumb"):
            ra = conn.execute("SELECT read_at FROM at_videos WHERE platform=? AND video_id=?", (plat, x["id"])).fetchone()
            if ra and (ra[0] or "") >= fresh:
                got += 1
                r = thumbs.fetch(kind, x["id"], x["thumb"])
        if r:
            x["thumb_local"] = r
            conn.execute("UPDATE at_videos SET thumb_local=? WHERE platform=? AND video_id=?", (r, plat, x["id"]))
        x["thumb"] = None  # 서명 주소(곧 만료 · 바깥에서 받은 주소)는 밖에 내보내지 않음 · 사본이 thumb_local 을 data: 로 바꿈
    conn.commit()


def export(conn):
    ensure(conn)
    plats = {}
    cols = ("platform, video_id, channel_id, channel, title, url, thumb, thumb_local, published, duration_s, "
            "COALESCE(views, views_ext) AS views, likes, comments, category, anime_game, own")
    prog = progress(conn)
    try:  # 시간당 v2 칸(vph.py · 두 번 이상 읽은 영상만 · 나머지는 평균만 또는 없음)
        import vph
        vph.ensure(conn)
        allv = vph.compute(conn)
    except Exception:  # noqa: BLE001
        allv = {}
    try:
        import adflag
        ads = adflag.applied(conn)
    except Exception:  # noqa: BLE001
        adflag, ads = None, set()
    skipped = set()
    for plat in ("youtube", "tiktok", "instagram"):
        metric = "views"
        if plat == "instagram":  # IG: 재생수(Graph view_count 또는 릴스 화면 ▶)가 절반 넘게 있으면 재생수 순, 아니면 좋아요 순
            tot, hv = conn.execute("SELECT COUNT(*), SUM(COALESCE(views, views_ext) IS NOT NULL) FROM at_videos WHERE platform='instagram'").fetchone()
            metric = "views" if tot and (hv or 0) >= tot / 2 else "likes"
        mexpr = "COALESCE(views, views_ext)" if metric == "views" else "likes"
        picked = {}
        q = f"SELECT {cols} FROM at_videos WHERE platform=? AND {mexpr} IS NOT NULL"

        def take(extra, args, n):  # 광고 추정 영상은 빼고 다음 영상으로 n 개 채움(12/16 · adflag.py · 우리 팀 줄은 그대로)
            got = 0
            for r in conn.execute(f"{q} {extra} ORDER BY {mexpr} DESC LIMIT ?", (plat, *args, n + len(ads))):
                if (plat, str(r[1])) in ads and not r[15]:
                    skipped.add(r[1])
                    continue
                picked.setdefault(r[1], r)
                got += 1
                if got >= n:
                    break
        take("", (), TOP_N)
        take("AND anime_game=1", (), TOP_N)
        for y in (2024, 2025, 2026):
            take("AND substr(published,1,4)=?", (str(y),), YEAR_N)
            take("AND anime_game=1 AND substr(published,1,4)=?", (str(y),), YEAR_N)
        take("AND own=1", (), 100)  # 우리 팀 영상 위 100(표시 · 비교용)
        if plat == "youtube":  # 롱폼(3분 넘음)도 따로 위 500 · 연도마다 위 200(12/14 · 쇼츠에 밀려 큰 롱폼이 빠지지 않게 · MYTHRA 1.14억이 2026 201위로 빠졌음)
            take("AND duration_s > 180", (), TOP_N)
            for y in (2024, 2025, 2026):
                take("AND duration_s > 180 AND substr(published,1,4)=?", (str(y),), YEAR_N)
            for y in (2024, 2025, 2026):  # 연도 전체도 위 200 → 300(경계에서 1억대가 빠지지 않게)
                take("AND substr(published,1,4)=?", (str(y),), YEAR_N + 100)
        items = sorted((_row(r) for r in picked.values()), key=lambda x: -(x[metric] or 0))
        if plat != "youtube":
            _local_thumbs(conn, plat, items)
        for x in items:
            r = (allv.get(plat) or {}).get(x["id"])
            x["vph"] = r["vph"] if r else None
            x["vph_at"] = r["vph_at"] if r else None
            x["age_x"] = r["age_x"] if r else None
            if r and r["vph_avg"] is not None:
                x["vph_avg"] = r["vph_avg"]
            else:  # 기록이 한 번뿐이어도 평균 시간당은 누적 ÷ 올린 뒤 시간(읽은 시각 기준)
                ra = conn.execute("SELECT read_at FROM at_videos WHERE platform=? AND video_id=?", (plat, x["id"])).fetchone()
                t1, t0 = (vph._dt(ra[0]) if ra else None) if allv else None, vph._dt(x["published"]) if allv else None
                v = x.get("views") if metric == "views" else x.get("likes")
                x["vph_avg"] = round(v / max(1.0, (t1 - t0).total_seconds() / 3600)) if (t1 and t0 and v) else None
        plats[plat] = {"metric": metric, "pct": prog[plat]["pct"], "items": items}
    if adflag:
        adflag.note("alltime", len(skipped))
    data = {"version": 1, "at": datetime.now(KST).isoformat(timespec="seconds"), "since": SINCE[:10],
            "progress": prog, "ad_dropped": len(skipped),
            "rule": (f"2024-01-01 이후 영상 · 플랫폼마다 누적 {'조회수'}(IG 는 좋아요) 위 {TOP_N}(전체) + 위 {TOP_N}(애니·게임) "
                     f"+ 연도마다 위 {YEAR_N}(전체 · 애니·게임) + YouTube 롱폼(3분 넘음) 위 {TOP_N} · 연도마다 위 {YEAR_N} + 연도 전체 위 {YEAR_N + 100} + 우리 팀 위 100 을 합친 것 · "
                     "모으는 곳 = 추적 채널 · 계정 + 넓은 목록 + 월별 애니·게임 TOP + 바깥 순위에서 놓친 큰 영상(총괄 recall) · 화면에서 거르고 정렬 · "
                     "anime_game = 분류 1·20 또는 제목·태그 말(애매한 것만 AI) · 위 2,000개는 30일마다 다시 읽음"),
            "platforms": plats}
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT)
    return {p: len(v["items"]) for p, v in plats.items()}


def run(daily=DAILY_UNITS):
    """매일 YouTube 수집 뒤(collect.py --youtube-only · catchup 으로 감싼 08:45 작업) 한 번 · 실패해도 수집은 그대로"""
    conn = sqlite3.connect(DB, timeout=60)
    try:
        ensure(conn)
        try:
            log(f"매일 수집에서 넘겨받음: {sync_from_daily(conn)}개")
        except sqlite3.Error as e:
            log(f"매일 수집 넘겨받기 실패: {e}")
        try:  # 시간당 레이더가 먼저(08:40 칸 · 같은 키 몫 · 12/8 총괄)
            import vph
            vph.radar(conn)
        except Exception as e:  # noqa: BLE001
            log(f"시간당 레이더 실패: {type(e).__name__}")
        run_youtube(conn, daily)
        for fn in (merge_monthly_archive, read_ig_reels):  # 0단위 · 바깥 묶음(있을 때만)
            try:
                fn(conn)
            except Exception as e:  # noqa: BLE001
                log(f"{fn.__name__} 실패: {type(e).__name__}")
        classify(conn)
        n = export(conn)
        log(f"밖으로: {n}")
    finally:
        conn.close()


def run_platform(plat):
    """TikTok 수집(08:40 · 14:40) · Instagram 수집(08:50 · 12:50 · 16:50) 끝에 한 번 · 하루 몫(30 · 20계정)을 다 쓰면 바로 끝"""
    conn = sqlite3.connect(DB, timeout=60)
    try:
        ensure(conn)
        n = run_tiktok(conn) if plat == "tiktok" else run_instagram(conn)
        if plat == "instagram":
            n += read_ig_reels(conn)
        if n:
            classify(conn)
            log(f"밖으로: {export(conn)}")
    finally:
        conn.close()


if __name__ == "__main__":
    import sys
    if "--export-only" in sys.argv:
        c = sqlite3.connect(DB, timeout=60)
        ensure(c)
        merge_monthly_archive(c)
        read_ig_reels(c)
        classify(c)
        print(export(c))
    else:
        run()
