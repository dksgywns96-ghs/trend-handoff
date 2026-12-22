"""훅 분석: 터진 영상의 자막 앞부분(첫 5초)만 받아 둔다 — 영상 파일은 받지 않음.

- 방법: 유튜브 다운로더와 같은 yt-dlp `-J --skip-download`(정보만) → 자막 목록에서 원래 언어 자막(json3) 하나만 받음.
  로그인 · 쿠키는 쓰지 않음. YouTube API 할당량은 안 씀.
- 하루 상한: HOOKS_DAILY_MAX 개(한국 날짜 · 실패도 셈). 한 번 받은 영상은 다시 받지 않음.
- 패턴 정리는 규칙 기반(analyze.hook_patterns). AI 요약은 쓰지 않음(쓰게 되면 explain.py 처럼 맥의 claude -p).
"""
import json
import shutil
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
YTDLP = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
HOOKS_DAILY_MAX = 10
FIRST_MS = 5000


def today():
    return datetime.now(KST).strftime("%Y-%m-%d")


def used_today(conn):
    return conn.execute("SELECT COUNT(*) FROM hooks WHERE substr(fetched_at,1,10)=?", (today(),)).fetchone()[0]


def _pick(info):
    """원래 언어 자막: 직접 올린 자막 → 자동 자막 '<언어>-orig' → 자동 자막 '<언어>' 순"""
    lang = (info.get("language") or "").split("-")[0]
    subs, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    tries = []
    if lang:
        tries += [("manual", subs, k) for k in subs if k.split("-")[0] == lang]
    tries += [("auto", auto, k) for k in auto if k.endswith("-orig")]
    if lang:
        tries += [("auto", auto, lang)]
    for kind, src, key in tries:
        for f in src.get(key) or []:
            if f.get("ext") == "json3" and f.get("url"):
                return kind, key, f["url"]
    return None, None, None


def first_seconds(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        j = json.load(r)
    words = []
    for e in j.get("events", []):
        if (e.get("tStartMs") or 0) >= FIRST_MS:
            break
        words.append("".join(s.get("utf8", "") for s in e.get("segs") or []))
    return " ".join(" ".join(words).split())


def fetch(conn, video_ids, log=print):
    left = HOOKS_DAILY_MAX - used_today(conn)
    have = {r[0] for r in conn.execute("SELECT video_id FROM hooks")}
    todo = [v for v in video_ids if v not in have][:max(0, left)]
    done = 0
    import scene_ai  # 유튜브 요청 공용 문지기(12/21 · ops_check/yt_gate.py) — 한 번에 하나 · 간격 · 봇 확인이면 쉬기
    for vid in todo:
        now = datetime.now(KST).isoformat(timespec="seconds")
        try:
            u = f"https://www.youtube.com/watch?v={vid}"
            try:
                r = scene_ai._yt_run([YTDLP, "--no-playlist", "--no-warnings", "--skip-download", "-J", "--", u], u, "info", 60)
            except scene_ai.GateWait as e:  # 쉬는 중 · 줄이 김 · 방금 봇 확인 → 실패로 안 적고(다음 회차에 다시) 이번 회차는 여기서 멈춤
                log(f"  · 자막 {vid}: {e} → 이번 회차 자막 읽기 멈춤")
                break
            if r.returncode != 0:
                raise RuntimeError((r.stderr or "yt-dlp 실패").strip().splitlines()[-1][:160])
            kind, lang, url = _pick(json.loads(r.stdout))
            text = first_seconds(url) if url else ""
            conn.execute("INSERT OR REPLACE INTO hooks VALUES (?,?,?,?,?,NULL)", (vid, lang, kind or "none", text, now))
            done += 1
        except Exception as e:  # 하나 실패해도 계속 · 실패도 하루 상한에 셈(같은 영상 계속 두드리지 않게)
            conn.execute("INSERT OR REPLACE INTO hooks VALUES (?,?,?,?,?,?)", (vid, None, "error", "", now, str(e)[:200]))
            log(f"  ✗ 자막 {vid}: {str(e)[:120]}")
        conn.commit()
    return done, len(todo), max(0, left - len(todo))
