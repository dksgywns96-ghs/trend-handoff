"""YouTube 좋아요 · 나중에 볼 동영상 · 만든 재생목록(팀 YouTube 계정 · 12/15 · 사용자 지시 '좋아요 · 저장함 영상과 채널들도 빼먹지 마')

읽기: 내장 브라우저(팀 계정 로그인 상태)로 재생목록 화면을 끝까지 내려 영상 ID · 채널 링크 · 제목만 읽어요(YouTube API 0 · 비용 0 · 읽기 전용).
      읽은 글은 맥의 data/yt_saved/ 에만 둬요(팀 자료 · 바깥에 안 올림).
넣기: python3 -B yt_saved.py <읽은파일.txt> [<읽은파일2.txt> …]
      줄 = 영상ID \t 채널링크(/@핸들 · /channel/UC…) \t 채널 이름 \t 제목 \t 목록 이름(없으면 '좋아요')
→ 표 yt_saved(영상 단위 · 목록마다 한 줄 · 지우지 않음)
→ 바깥 영상(우리 팀 3채널 빼고 · 음악 목록 빼고)은 레퍼런스 표 video_seed 에 '좋아요 레퍼런스'(status='saved' · 분석 줄 안 기다림)로
→ 취향 지문(taste.py)이 좋아요 채널 몫 · 제목 태그를 씀
"""
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "data" / "tracker.db"
KST = timezone(timedelta(hours=9))
OWN_CH = {"/@ghs707x", "/@ghs_pp", "/@ghs_dd"}
VID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
CH_RE = re.compile(r"/(@[^/?#\s]{1,100}|channel/UC[A-Za-z0-9_-]{22})")


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS yt_saved (video_id TEXT, list TEXT, channel TEXT, channel_name TEXT, title TEXT,
        pos INTEGER, own INTEGER, read_at TEXT, PRIMARY KEY(video_id, list))""")
    import scene_ai
    scene_ai.ensure(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(video_seed)")}
    if "src" not in cols:  # 레퍼런스가 어디서 왔나(manual = 화면에서 넣음 · yt_like · yt_list:이름)
        conn.execute("ALTER TABLE video_seed ADD COLUMN src TEXT DEFAULT 'manual'")


def ch_key(ch):
    """'/@Handle' → '@handle' · '/channel/UC…' → 'UC…'(대소문자 그대로) · 없으면 ''"""
    m = CH_RE.fullmatch((ch or "").strip())
    if not m:
        return ""
    g = m.group(1)
    if g.startswith("@"):
        from urllib.parse import unquote
        return "@" + unquote(g[1:]).lower()
    return g.split("/", 1)[1]


def own_ids(conn):
    ids = set()
    try:
        ids = {r[0] for r in conn.execute("SELECT v.video_id FROM videos v JOIN channels c ON c.channel_id = v.channel_id WHERE c.own = 1")}
    except sqlite3.Error:
        pass
    return ids


MUSIC_KINDS = ("노래", "펑크", "비트만", "비트만 있는 노래", "힙합", "쇼츠용 브금", "보컬로이드", "보컨로이드", "horror_song", "jpop")


def music_list(lst):
    """재생목록 이름 → '음악:종류'(음악 목록이면) · 아니면 그대로(12/15 · 비서2 playlists_new 의 list 가 '노래' 처럼 와도 음악으로)"""
    lst = str(lst or "").strip()
    if lst.startswith("음악:"):
        lst = lst[3:].strip()
    elif lst not in MUSIC_KINDS:
        return lst
    lst = {"보컨로이드": "보컬로이드", "비트만 있는 노래": "비트만"}.get(lst, lst)
    return "음악:" + lst


def is_music(lst):
    return (lst or "").startswith("음악:")


PLAYLISTS_JSON = Path(__file__).resolve().parent / "data" / "taste_playlists.json"


def write_playlists(conn, force=False):
    """음악 팀용 팀 음악 재생목록 파일(12/15 · 맥 안 · 외부 업로드 금지) · 곡 목록이 바뀐 날만 새로 씀 → 곡 수 또는 None"""
    import json
    rows = [{"video_id": v, "title": t or "", "channel": cn or ch or "", "playlist": l[3:], "kind": l[3:], "added_at": (a or "")[:10] or None}
            for v, t, ch, cn, l, a in conn.execute(
                "SELECT video_id, title, channel, channel_name, list, read_at FROM yt_saved WHERE list LIKE '음악:%' ORDER BY list, pos, video_id")]
    rows = [{k: x for k, x in r.items() if x is not None} for r in rows]
    try:
        old = json.loads(PLAYLISTS_JSON.read_text(encoding="utf-8"))
        if not force and old.get("songs") == rows:
            return None
    except (OSError, ValueError):
        pass
    out = {"updated": datetime.now(KST).date().isoformat(), "source": "팀 YouTube 계정 재생목록(내장 브라우저로 화면에서 읽음 · 맥 안에서만 · 외부 업로드 금지)",
           "count": len(rows), "songs": rows}
    tmp = PLAYLISTS_JSON.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(PLAYLISTS_JSON)
    return len(rows)


def ingest(conn, paths):
    rows = []
    for p in paths:
        default = "좋아요" if "likes" in Path(p).name else "목록"
        for i, ln in enumerate(Path(p).read_text(encoding="utf-8").splitlines()):
            f = (ln.split("\t") + ["", "", "", "", ""])[:5]
            vid, ch, cname, title, lst = (x.strip() for x in f)
            rows.append((vid, ch, cname, title, lst or default, i))
    return put_rows(conn, rows)


def put_rows(conn, rows):
    """[(영상ID, 채널링크 또는 '@핸들', 채널 이름, 제목, 목록 이름, 순서)] → yt_saved + 바깥 영상은 레퍼런스(saved)"""
    ensure(conn)
    now = datetime.now(KST).isoformat(timespec="seconds")
    own_v = own_ids(conn)
    own_cids = {r[0] for r in conn.execute("SELECT channel_id FROM channels WHERE own=1")}
    n = Counter()
    for vid, ch, cname, title, lst, i in rows:
            vid, ch, cname, title, lst = (str(x or "").strip() for x in (vid, ch, cname, title, lst))
            if not VID_RE.fullmatch(vid) or title == "모두 재생":
                continue
            if ch.startswith("@") or ch.startswith("UC"):
                ch = "/" + (ch if ch.startswith("@") else "channel/" + ch)
            key = ch_key(ch)
            own = int(ch.lower() in OWN_CH or vid in own_v or key in own_cids)
            conn.execute("""INSERT INTO yt_saved (video_id, list, channel, channel_name, title, pos, own, read_at) VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(video_id, list) DO UPDATE SET channel=COALESCE(NULLIF(excluded.channel,''), yt_saved.channel),
                  channel_name=COALESCE(NULLIF(excluded.channel_name,''), yt_saved.channel_name), title=excluded.title, pos=excluded.pos,
                  own=MAX(yt_saved.own, excluded.own), read_at=excluded.read_at""",
                         (vid, lst, key, cname[:60], title[:200], i, own, now))
            n["rows"] += 1
            n["own" if own else "out"] += 1
            if own or is_music(lst):
                continue
            src = "yt_like" if lst == "좋아요" else "yt_list:" + lst[:30]
            cur = conn.execute("""INSERT INTO video_seed (platform, video_id, url, memo, title, added_at, status, src) VALUES ('youtube',?,?,'',?,?,'saved',?)
                ON CONFLICT(platform, video_id) DO NOTHING""", (vid, f"https://www.youtube.com/watch?v={vid}", title[:200], now, src))
            n["ref_new"] += cur.rowcount
    conn.commit()
    return n


def liked_channels(conn):
    """좋아요 · 영상 목록(음악 목록 빼고)의 바깥 채널 → {채널키: 개수}"""
    ensure(conn)
    c = Counter()
    for (k,) in conn.execute("SELECT channel FROM yt_saved WHERE own=0 AND channel != '' AND list NOT LIKE '음악:%'"):
        c[k] += 1
    return c


def tracked_keys(conn):
    """추적 중인 YouTube 채널의 키(채널 ID · @핸들 소문자) → channel_id"""
    m = {}
    for cid, h, entry in conn.execute("SELECT channel_id, handle, entry FROM channels WHERE active=1"):
        m[cid] = cid
        if h:
            m[h.lower()] = cid
        e = (entry or "").rstrip("/").rsplit("/", 1)[-1]
        if e.startswith("@"):
            m[e.lower()] = cid
    return m


def report(conn):
    lk = liked_channels(conn)
    tk = tracked_keys(conn)
    untracked = {k: n for k, n in lk.items() if k not in tk}
    return {"channels": len(lk), "tracked": len(lk) - len(untracked), "untracked": len(untracked),
            "untracked_2plus": sum(1 for n in untracked.values() if n >= 2),
            "top_untracked": sorted(untracked.items(), key=lambda x: -x[1])[:25]}


if __name__ == "__main__":
    c = sqlite3.connect(DB, timeout=60)
    if len(sys.argv) > 1:
        print(dict(ingest(c, sys.argv[1:])))
    import json
    print(json.dumps(report(c), ensure_ascii=False, indent=1))
