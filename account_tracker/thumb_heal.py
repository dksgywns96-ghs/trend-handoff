"""그림 고침 (2026-12-08 · 총괄 지시 · 사용자 '표지 문제를 주기적으로 점검하고 실시간으로 처리해서 최대한 개선') · 비용 0

보기 사본을 만드는 30분 주기(snapshot_deploy.py) 바로 앞에서 돌아요.
- 대상: tt_videos(올린 지 1년 안) · ig_media(지금 추적 중인 계정)에서 그림 파일이 없거나 · 4KB 미만 · 한 색(까만 · 흰) 그림.
  화면에 보이는 것(보고서 recs · 이번 달 TOP · 채널 영상)을 먼저, 그다음 최근 올린 순.
- 한 번에 최대 30장:
  · TikTok: 저장된 표지 주소 → (안 되면) 그 영상 하나 yt-dlp 다시 읽기 cover → dynamicCover → originCover
            → 표지가 모두 까만 그림이면 영상 장면(1초 · 1/4 · 1/2 지점)을 그림으로(한 번에 3개까지)
  · Instagram: 저장된 thumbnail_url → (영상이 아니면) media_url · 영상인데 표지 주소가 없으면 다음 수집 때 영상 장면으로(instagram.save)
- 못 찾으면 시도 횟수를 적고(tt_thumb_try · ig_thumb_try) 하루 1번 · 최대 3일 다시.
- TikTok 다시 읽기는 한 번에 8개 · 5~9초 쉼 · 막힘(403 · 429 · 캡차 · 로그인) 2번이면 그 회차 멈춤 · TikTok 수집 중이면 건너뜀.
- 이미 받아 둔 그림의 '한 색' 검사는 새로 생기거나 바뀐 파일만(thumb_checked) — 30분마다 전부 다시 보지 않아요.
- 표지 일감 파일(`thumb_task.json` · 🩺 검사 직원 · 총괄이 보낸 id 목록)이 있으면 그것부터.
- 결과 한 줄: logs/thumb_heal.log · 마지막 결과 data/thumb_heal.json
"""
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import thumbs  # noqa: E402
import tiktok  # noqa: E402

DB = HERE / "data" / "tracker.db"
LOG = HERE / "logs" / "thumb_heal.log"
OUT = HERE / "data" / "thumb_heal.json"
TASK = HERE / "thumb_task.json"
MAX = 30
DLP_MAX = 8
FRAME_MAX = 3
STOP_AFTER = 2
BLOCK_WORDS = ("403", "429", "captcha", "too many", "login", "verify")
KST = timezone(timedelta(hours=9))


def _log(msg):
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now(KST).strftime('%Y-%m-%d %H:%M')} · {msg}\n")


def _tables(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS tt_cover_blank (video_id TEXT PRIMARY KEY, at TEXT)")  # 표지 후보가 모두 까만 영상
    conn.execute("CREATE TABLE IF NOT EXISTS thumb_checked (rel TEXT PRIMARY KEY, size INTEGER, mtime REAL, bad INTEGER)")
    conn.execute("CREATE TABLE IF NOT EXISTS tt_thumb_try (video_id TEXT PRIMARY KEY, tries INTEGER, last_day TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS ig_thumb_try (media_id TEXT PRIMARY KEY, tries INTEGER, last_day TEXT)")


def _visible():
    """보고서에서 화면에 보이는 TikTok · IG 영상 id(먼저 고칠 것) → {'tt': [...], 'ig': [...]} (순서 유지)"""
    out = {"tt": [], "ig": []}
    try:
        r = json.loads((HERE / "web" / "report.json").read_text(encoding="utf-8"))
    except Exception:
        return out
    seen = set()

    def add(p, v):
        k = {"tiktok": "tt", "instagram": "ig"}.get(p)
        vid = str((v or {}).get("id") or "")
        if k and vid and (k, vid) not in seen:
            seen.add((k, vid))
            out[k].append(vid)
    for p in ("tiktok", "instagram"):
        for v in ((r.get("recs") or {}).get(p) or []):
            add(p, v)
    for p in ("tiktok", "instagram"):
        for items in (((r.get("monthly") or {}).get("data") or {}).get(p) or {}).values():
            for v in (items or [])[:60]:
                add(p, v)
    for c in r.get("channels") or []:
        if c.get("platform") in ("tiktok", "instagram"):
            for v in (c.get("videos") or [])[:12]:
                add(c["platform"], v)
    return out


def _task_ids():
    try:
        t = json.loads(TASK.read_text(encoding="utf-8"))
        return {k: [str(x) for x in (t.get(k) or []) if thumbs.ID_RE.fullmatch(str(x))][:60] for k in ("tt", "ig")}
    except Exception:
        return {"tt": [], "ig": []}


def _bad_saved(conn, kind, r):
    """받아 둔 그림이 빈 그림인지(새로 생기거나 바뀐 파일만 다시 봄)"""
    p = thumbs.path_of(r)
    if not p or not p.is_file():
        return True
    st = p.stat()
    row = conn.execute("SELECT size, mtime, bad FROM thumb_checked WHERE rel=?", (r,)).fetchone()
    if row and row[0] == st.st_size and abs(row[1] - st.st_mtime) < 1:
        return bool(row[2])
    bad = st.st_size < thumbs.MIN_BYTES.get(kind, 0) // 4 or (kind in thumbs.BLANK_CHECK and thumbs.blank(p) is True)
    conn.execute("INSERT OR REPLACE INTO thumb_checked VALUES (?,?,?,?)", (r, st.st_size, st.st_mtime, 1 if bad else 0))
    return bad


def _retry_ok(conn, table, col, vid, day):
    r = conn.execute(f"SELECT tries, last_day FROM {table} WHERE {col}=?", (vid,)).fetchone()
    return not r or (r[0] < 3 and r[1] != day)


def _failed(conn, table, col, vid, day):
    conn.execute(f"""INSERT INTO {table} VALUES (?,1,?) ON CONFLICT({col}) DO UPDATE SET
        tries = tries + (CASE WHEN last_day = excluded.last_day THEN 0 ELSE 1 END), last_day = excluded.last_day""", (vid, day))


def _tt_busy():
    try:
        return subprocess.run(["/usr/bin/pgrep", "-f", "collect.py --tiktok-only"], capture_output=True).returncode == 0
    except Exception:
        return False


def _dlp_json(url):
    try:
        p = _run_dlp_json(url)
    except subprocess.TimeoutExpired:
        return None, True  # 오래 걸림 = 막힘으로 셈(검토 12/8)
    if p.returncode != 0:
        msg = ((p.stderr or "").strip().splitlines()[-1:] or [""])[0].lower()
        return None, any(k in msg for k in BLOCK_WORDS)
    try:
        return json.loads(p.stdout or "{}"), False
    except ValueError:
        return None, False


def _run_dlp_json(url):
    return subprocess.run([tiktok.YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--skip-download", "-J", "--no-warnings", "--", url],
                          capture_output=True, text=True, timeout=90)


def _dlp_frame(vid, url, duration):
    """까만 표지 영상: 가장 작은 화질 하나를 맥 임시 폴더에 받아 장면을 그림으로(25MB 까지 · 받은 영상은 바로 지움)"""
    with tempfile.TemporaryDirectory(prefix="heal_", dir=str(thumbs.DIR)) as td:
        try:
            p = subprocess.run([tiktok.YTDLP, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--no-warnings", "--no-playlist", "--no-part",
                                "-f", "worst[ext=mp4]/worst", "--max-filesize", "25M", "-o", str(Path(td) / "v.%(ext)s"), "--", url],
                               capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            return None, True
        files = [f for f in Path(td).iterdir() if f.is_file() and f.name.startswith("v.")]
        if p.returncode != 0 or not files:
            msg = ((p.stderr or "").strip().splitlines()[-1:] or [""])[0].lower()
            return None, any(k in msg for k in BLOCK_WORDS)
        return thumbs.frame("tt", vid, str(files[0]), duration), False


def _all_blank(cands):
    """표지 후보를 실제로 받아 보니 모두 빈(까만 · 한 색) 그림인지 — 네트워크 실패는 False(원래 표지를 버리지 않게 · 검토 12/8)"""
    seen = 0
    with tempfile.TemporaryDirectory(prefix="blk_", dir=str(thumbs.DIR)) as td:
        for i, u in enumerate(cands or []):
            if not thumbs.ok_url(u):
                continue
            try:
                req = thumbs.urllib.request.Request(u, headers={"User-Agent": thumbs.UA, "Accept": "image/*"})
                with thumbs._OPENER.open(req, timeout=15) as res:
                    body = res.read(thumbs.MAX_BYTES + 1)
            except Exception:
                return False
            if len(body) > thumbs.MAX_BYTES:
                return False
            p = Path(td) / f"c{i}"
            p.write_bytes(body)
            if len(body) >= 300 and thumbs.blank(p) is not True:
                return False
            seen += 1
    return seen > 0


def _clean_tmp():
    for pat in (".fr_*", ".out_*", ".in_*", ".bl_*"):
        for f in thumbs.DIR.glob(pat):
            try:
                if time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
            except OSError:
                pass


def run(log=_log, max_n=MAX):
    t0 = time.monotonic()
    _clean_tmp()
    day = datetime.now(KST).strftime("%Y-%m-%d")
    conn = sqlite3.connect(DB, timeout=60)
    _tables(conn)
    res = {"at": datetime.now(KST).isoformat(timespec="seconds"), "checked_new": 0, "bad_found": 0,
           "tt": {"targets": 0, "fixed": 0, "cdn": 0, "ytdlp": 0, "frame": 0, "failed": 0, "blocks": 0, "skipped_busy": False},
           "ig": {"targets": 0, "fixed": 0, "failed": 0, "no_url": 0}, "task": False}
    vis, task = _visible(), _task_ids()
    res["task"] = bool(task["tt"] or task["ig"])
    cut = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%d")

    # ── TikTok ──
    rows = {r[0]: r for r in conn.execute("""SELECT v.video_id, v.handle, v.url, v.thumb, v.thumb_file, v.duration_s, v.published FROM tt_videos v
        WHERE v.published >= ?""", (cut,)).fetchall()
            if thumbs.ID_RE.fullmatch(str(r[0])) and thumbs.ID_RE.fullmatch(str(r[1] or "").lstrip("@").replace(".", "_"))}
    order = [x for x in task["tt"] + vis["tt"] if x in rows]
    order += [r[0] for r in sorted(rows.values(), key=lambda r: r[6] or "", reverse=True) if r[0] not in set(order)]
    tt_todo = []
    for vid in dict.fromkeys(order):
        r = rows[vid]
        tf = r[4] or ""
        if tf:
            before = conn.total_changes
            bad = _bad_saved(conn, "tt", tf)
            if conn.total_changes != before:
                res["checked_new"] += 1
            if not bad:
                continue
            res["bad_found"] += 1
            p = thumbs.path_of(tf)
            if p and p.is_file():
                p.unlink()  # 빈 그림은 지우고 다시 받기
            conn.execute("UPDATE tt_videos SET thumb_file=NULL WHERE video_id=?", (vid,))
        elif thumbs.have("tt", vid):
            conn.execute("UPDATE tt_videos SET thumb_file=? WHERE video_id=?", (thumbs.rel("tt", vid), vid))
            continue
        if vid in task["tt"] or _retry_ok(conn, "tt_thumb_try", "video_id", vid, day):
            tt_todo.append(r)
    conn.commit()
    res["tt"]["targets"] = len(tt_todo)
    busy = _tt_busy()
    res["tt"]["skipped_busy"] = busy
    dlp = frames = 0
    for r in tt_todo[:max_n]:
        vid, h, url, th, _tf, dur, _pub = r
        full = False  # 이번에 끝까지 해 봤는지(다시 읽기 · 장면까지) — 몫이 모자라 못 해 본 것은 실패로 안 셈
        got = thumbs.fetch("tt", vid, [th]) if th else None
        if got:
            res["tt"]["cdn"] += 1
        elif not busy and res["tt"]["blocks"] < STOP_AFTER and dlp < DLP_MAX and time.monotonic() - t0 < 600:
            if dlp:
                time.sleep(random.uniform(5, 9))
            dlp += 1
            u = url if (url or "").startswith("https://www.tiktok.com/") else f"https://www.tiktok.com/{h}/video/{vid}"
            d, blocked = _dlp_json(u)
            if blocked:
                res["tt"]["blocks"] += 1
            if not d and not blocked:
                full = True  # 영상이 없어졌거나 비공개
            if d:
                cands = tiktok.cover_cands(d)
                got = thumbs.fetch("tt", vid, cands)
                if got:
                    res["tt"]["ytdlp"] += 1
                elif frames < FRAME_MAX and _all_blank(cands):
                    full = True  # 표지 후보가 모두 까만 그림 → 영상 장면
                    frames += 1
                    got, blocked = _dlp_frame(vid, u, d.get("duration") or dur)
                    if blocked:
                        res["tt"]["blocks"] += 1
                    conn.execute("INSERT OR REPLACE INTO tt_cover_blank VALUES (?,?)", (vid, res["at"]))
                    if got:
                        res["tt"]["frame"] += 1
        if got:
            conn.execute("UPDATE tt_videos SET thumb_file=? WHERE video_id=?", (got, vid))
            conn.execute("DELETE FROM tt_thumb_try WHERE video_id=?", (vid,))
            res["tt"]["fixed"] += 1
        elif full:
            _failed(conn, "tt_thumb_try", "video_id", vid, day)
            res["tt"]["failed"] += 1
        else:
            res["tt"]["later"] = res["tt"].get("later", 0) + 1  # 이번 회차 몫이 모자람 → 다음 30분 회차
        conn.commit()

    # ── Instagram(지금 추적 중인 계정) ──
    left = max(0, max_n - len(tt_todo[:max_n]))
    rows = {r[0]: r for r in conn.execute("""SELECT m.media_id, m.thumb, m.thumb_file, m.media_type FROM ig_media m
        JOIN ig_accounts a ON a.handle = m.handle WHERE a.active = 1""").fetchall()}
    order = [x for x in task["ig"] + vis["ig"] if x in rows]
    order += [x for x in rows if x not in set(order)]
    ig_todo = []
    for mid in dict.fromkeys(order):
        r = rows[mid]
        if r[2]:
            p = thumbs.path_of(r[2])
            if p and p.is_file():
                continue
            conn.execute("UPDATE ig_media SET thumb_file=NULL WHERE media_id=?", (mid,))
        elif thumbs.have("ig", mid):
            conn.execute("UPDATE ig_media SET thumb_file=? WHERE media_id=?", (thumbs.rel("ig", mid), mid))
            continue
        if not r[1]:
            res["ig"]["no_url"] += 1  # Meta 가 표지 주소를 안 줌 → 다음 수집 때(영상이면 장면 그림)
            continue
        if mid in task["ig"] or _retry_ok(conn, "ig_thumb_try", "media_id", mid, day):
            ig_todo.append(r)
    res["ig"]["targets"] = len(ig_todo)
    conn.commit()  # 12/18: 그림 받기(인터넷) 전에 쓰기를 끝냄 → 받는 동안 DB 쓰기 잠금을 붙잡지 않음(서버 '맥이 잠들어' 오류 원인)
    for r in ig_todo[:max(left, 10)]:
        got = thumbs.fetch("ig", r[0], [r[1]])
        if got:
            conn.execute("UPDATE ig_media SET thumb_file=? WHERE media_id=?", (got, r[0]))
            conn.execute("DELETE FROM ig_thumb_try WHERE media_id=?", (r[0],))
            res["ig"]["fixed"] += 1
        else:
            _failed(conn, "ig_thumb_try", "media_id", r[0], day)
            res["ig"]["failed"] += 1
        conn.commit()  # 한 장마다(TikTok 쪽과 같게)
    conn.commit()
    conn.close()
    if res["task"]:
        try:
            TASK.rename(TASK.with_name(f"thumb_task.done_{day}.json"))
        except OSError:
            pass
    res["sec"] = round(time.monotonic() - t0, 1)
    try:
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    T, I = res["tt"], res["ig"]
    log(f"그림 고침 · TikTok 고침 {T['fixed']}/{T['targets']}(주소 {T['cdn']} · 다시 읽기 {T['ytdlp']} · 장면 {T['frame']}) · 다음 회차 {T.get('later', 0)} · 막힘 {T['blocks']}"
        + (" · TikTok 수집 중이라 다시 읽기 건너뜀" if T["skipped_busy"] else "")
        + f" · IG 고침 {I['fixed']}/{I['targets']} · IG 주소 없음 {I['no_url']} · 빈 그림 찾음 {res['bad_found']} · 새로 검사 {res['checked_new']} · {res['sec']}초")
    return res


if __name__ == "__main__":
    print(json.dumps(run(log=print), ensure_ascii=False))
