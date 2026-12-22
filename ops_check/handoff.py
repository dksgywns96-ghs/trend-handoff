#!/usr/bin/env python3
"""넘겨주기 점검 (총괄 관리 · 2026-12-08 · 읽기 전용 · 비용 0)

까닭: 12/8 Instagram 저장 목록에서 '개인 계정'으로 판정된 12곳이 부계정 읽기 목록으로 넘어가지 않았어요.
     개인 계정 읽기(비서 · 부계정)는 🏠 학습 칸 길에만 연결됐고, 먼저 있던 길(저장 목록 [A] 정기 수집 · [B] 확인)은
     'notpro' 표시만 하고 멈췄어요. 어느 점검도 "표시는 됐는데 다음 단계가 없는 자료"를 보지 않았어요.

그래서 이 점검은 '만든 쪽 → 받는 쪽' 길(넘겨주기 지도 `ops_check/넘겨주기_지도.md`)마다
"앞 단계에서 멈춘 채 다음 단계로 안 간 것"을 찾아요. 고치지 않고 알리기만 해요(health.py 가 부름).

check(add, ideas) — add(level, name, msg) · level = ok | warn | bad
"""
import json
import re
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "account_tracker" / "data" / "tracker.db"
MX = ROOT / "market_ext"
READLIST = MX / "읽기목록.json"
BOARD = ROOT / "작업현황판.md"
UPLOAD_PREFIX = ("bilibili", "douyin", "spytrend", "hypeauditor", "hypeauditor_tiktok", "x")  # market_ext → data/market 로 올라가야 하는 것


def _q(sql, args=()):
    if not DB.exists():
        return None
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()
    except Exception:
        return None


def _readlist():
    try:
        return json.loads(READLIST.read_text(encoding="utf-8")).get("items", [])
    except Exception:
        return []


def check(add, ideas, now):
    today = now.date()
    items = _readlist()
    queued_ig = {re.sub(r"[/?#].*$", "", (i.get("url") or "").split("instagram.com/")[-1]).lower()
                 for i in items if i.get("platform") == "instagram"}

    # H1 · H2 Instagram 개인 계정 → 부계정 읽기 목록(저장 목록 [A] 정기 수집 · [B] 확인 · 학습 칸)
    a = _q("SELECT handle FROM ig_accounts WHERE active=1 AND own=0 AND (status='notpro' OR error LIKE '계정을 찾지%')") or []
    b = _q("SELECT handle FROM ig_ref WHERE grp='B' AND check_status='notpro'") or []
    miss = sorted({h.lower() for (h,) in a + b} - queued_ig)
    if miss:
        add("bad", "⑦ 넘겨주기 · IG 개인 계정 → 부계정 읽기", f"{len(miss)}곳이 '프로페셔널 아님'으로 멈춘 채 읽기 목록에 없어요({', '.join(miss[:5])}{' …' if len(miss) > 5 else ''}) → 계정 추적")
    else:
        add("ok", "⑦ 넘겨주기 · IG 개인 계정 → 부계정 읽기", f"멈춘 곳 없음(읽기 목록 Instagram {len(queued_ig)}곳)")

    # H1b IG 개인 계정이 '대기'로 들어갔는데 부계정 읽기(instagram_personal_*.json)가 3시간 넘게 안 옴(사용자 지시 12/8 '실패하면 안 돼')
    try:
        _ig_personal_wait(add, now)
    except Exception as e:
        add("warn", "⑦ 넘겨주기 · IG 개인 계정 대기 → 부계정 읽기", f"점검 실패({type(e).__name__})")
    # H2b 비서가 읽은 IG 개인 계정 파일이 1시간 넘게 계정 추적에 안 들어감(ig_personal_files 에 없음)
    try:
        import os as _os
        done = {r[0] for r in (_q("SELECT name FROM ig_personal_files") or [])}
        late = [f.name for f in MX.glob("instagram_personal_*.json")
                if f.name not in done and (now.timestamp() - _os.path.getmtime(f)) > 3600]
        if late:
            add("bad", "⑦ 넘겨주기 · 부계정 읽은 파일 → 계정 추적", f"읽은 파일 {len(late)}개가 1시간 넘게 안 들어감({', '.join(sorted(late)[:3])}) → 계정 추적(ig_personal.ingest)")
        else:
            add("ok", "⑦ 넘겨주기 · 부계정 읽은 파일 → 계정 추적", "읽은 파일 모두 들어감(또는 1시간 안)")
    except Exception as e:
        add("warn", "⑦ 넘겨주기 · 부계정 읽은 파일 → 계정 추적", f"점검 실패({type(e).__name__})")
    # H3 읽기 목록에 넣은 지 이틀이 지나도 '대기'인 학습(받는 쪽이 안 읽음)
    old = _q("SELECT platform, url, at FROM learn_log WHERE state='queued' AND at < ?",
             ((now - timedelta(hours=48)).strftime("%Y-%m-%d %H:%M"),)) or []
    if old:
        add("warn", "⑦ 넘겨주기 · 읽기 목록 → 비서 읽기", f"넣은 지 이틀 넘게 '대기'인 학습 {len(old)}곳({', '.join(sorted({p for p, _, _ in old}))}) → 비서 회차가 이 줄을 읽는지 확인")
    # H4 '학습 중'에서 멈춘 것
    stuck = _q("SELECT platform, url FROM learn_log WHERE state='running' AND at < ?",
               ((now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"),)) or []
    if stuck:
        add("bad", "⑦ 넘겨주기 · 학습 칸 → 맥 학습", f"'학습 중'으로 2시간 넘게 멈춘 것 {len(stuck)}개 → 계정 추적")

    # H5 계속 실패하는데 아무도 안 고치는 계정(3일 이상)
    tf = _q("SELECT COUNT(*) FROM tt_accounts WHERE active=1 AND fail_days>=3")
    igf = _q("SELECT COUNT(*) FROM ig_accounts WHERE active=1 AND fail_days>=3 AND status!='notpro'")
    n = (tf[0][0] if tf else 0) + (igf[0][0] if igf else 0)
    if n:
        add("warn", "⑦ 넘겨주기 · 계속 실패하는 계정", f"3일 넘게 실패 중인 TikTok · Instagram 계정 {n}곳 → 계정 추적(빼거나 다른 길로)")

    # H6 맥에서 만든 자료(market_ext)가 사이트 자료(data/market)로 안 올라감 — 어제까지 만든 것
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "--name-only", "origin/main", "data/market/"],
                           capture_output=True, text=True, timeout=30)
        up = {Path(x).name for x in r.stdout.split()}
        lost = []
        for f in MX.glob("*.json"):
            m = re.fullmatch(r"(.+?)_(\d{4}-\d{2}-\d{2})\.json", f.name)
            if not m or m.group(1) not in UPLOAD_PREFIX:
                continue
            d = datetime.strptime(m.group(2), "%Y-%m-%d").date()
            if d < today and (today - d).days <= 3 and f.name not in up:
                lost.append(f.name)
        if lost:
            add("bad", "⑦ 넘겨주기 · 맥 자료 → 사이트 자료", f"올라가지 않은 파일 {len(lost)}개({', '.join(sorted(lost)[:4])}) → 키워드(올리기)")
        else:
            add("ok", "⑦ 넘겨주기 · 맥 자료 → 사이트 자료", "어제까지 만든 자료 모두 올라감")
    except Exception:
        pass

    # H7 현황판 '진행 중' 줄이 이틀 넘게 그대로(지시는 했는데 📬 이 없음)
    try:
        txt = BOARD.read_text(encoding="utf-8")
        sec = txt.split("## 진행 중", 1)[1]
        sec = re.split(r"\n## |\n\| 세션", sec, 1)[0]
        stale = []
        for ln in sec.splitlines():
            if not ln.startswith("- "):
                continue
            m = re.search(r"(\d{1,2})/(\d{1,2})", ln)
            if not m:
                continue
            try:
                d = datetime(today.year, int(m.group(1)), int(m.group(2))).date()
            except ValueError:
                continue
            if 2 <= (today - d).days <= 60:
                stale.append(re.sub(r"[*\[\]`]", "", ln[2:])[:40])
        if stale:
            add("warn", "⑦ 넘겨주기 · 지시 → 📬", f"이틀 넘게 '진행 중'인 일 {len(stale)}개(예: {stale[0]}…) → 총괄이 담당 세션에 확인")
    except Exception:
        pass

    # H10 · H11 브리프 카드 영상 → 한국어 설명(video_explain · china_explain) — 브리프가 나온 지 하루 넘었는데 설명 없는 카드
    try:
        _explain_gap(add, now)
    except Exception as e:
        add("warn", "⑦ 넘겨주기 · 브리프 카드 → 한국어 설명", f"점검 실패({type(e).__name__})")

    # H18 비슷한 채널 후보 파일(market_ext/candidates) → 계정 추적 후보 표(suggest_files) — 2시간 넘게 안 합쳐짐
    try:
        import os as _os
        seen = {r[0]: float(r[1] or 0) for r in (_q("SELECT name, mtime FROM suggest_files") or [])}
        late = []
        for f in (MX / "candidates").glob("*.json"):
            mt = _os.path.getmtime(f)
            if abs(seen.get(f.name, -1) - mt) > 1 and (now.timestamp() - mt) > 7200:
                late.append(f.name)
        if late:
            add("bad", "⑦ 넘겨주기 · 후보 파일 → 계정 추적 후보 표", f"후보 파일 {len(late)}개가 2시간 넘게 안 합쳐짐({', '.join(sorted(late)[:3])}) → 계정 추적")
        else:
            add("ok", "⑦ 넘겨주기 · 후보 파일 → 계정 추적 후보 표", "후보 파일 모두 합쳐짐(또는 2시간 안)")
    except Exception as e:
        add("warn", "⑦ 넘겨주기 · 후보 파일 → 계정 추적 후보 표", f"점검 실패({type(e).__name__})")


DM = ROOT / "data" / "market"
_VIDEO_RE = re.compile(r"youtube\.com/(watch|shorts/)|youtu\.be/|tiktok\.com/.+/video/|instagram\.com/(p|reel|reels)/")
_CHINA_RE = re.compile(r"bilibili\.com/video/|b23\.tv/|douyin\.com/(video|hot)/|v\.douyin\.com/")


def _ekey(url):
    """자료형식_data_market.md 키 규칙: sha1(주소 ? 앞)[:16] · YouTube watch · youtu.be 는 watch?v=<11자> 로 맞춤."""
    import hashlib
    u = url.strip()
    m = re.search(r"(?:youtube\.com/watch\?(?:.*&)?v=|youtu\.be/)([\w-]{11})", u)
    u = f"https://www.youtube.com/watch?v={m.group(1)}" if m else u.split("?")[0]
    return hashlib.sha1(u.encode("utf-8")).hexdigest()[:16]


def _explain_gap(add, now):
    now = now.replace(tzinfo=None)  # 시각은 한국 시각 · 파일 시각(시간대 없음)과 빼기 위해(12/8 TypeError 고침)
    briefs = sorted(DM.glob("brief_*.json"))
    if not briefs:
        return
    b = json.loads(briefs[-1].read_text(encoding="utf-8"))
    gen = datetime.strptime(b.get("generated", "")[:16], "%Y-%m-%d %H:%M")
    if (now - gen) < timedelta(hours=24):
        add("ok", "⑦ 넘겨주기 · 브리프 카드 → 한국어 설명", f"브리프 {b.get('week')} 나온 지 하루 안(설명 작업 11:00 · 18:30 기다림)")
        return
    have = {}
    for f in ("video_explain.json", "china_explain.json"):
        p = DM / f
        have[f] = set((json.loads(p.read_text(encoding="utf-8")).get("items") or {}) if p.exists() else {})
    miss = {"video_explain.json": [], "china_explain.json": []}
    total = 0
    for sec in b.get("sections") or []:
        for pf in sec.get("platforms") or []:
            for it in pf.get("items") or []:
                url = it.get("url") or ""
                f = "china_explain.json" if _CHINA_RE.search(url) else "video_explain.json" if _VIDEO_RE.search(url) else None
                if not f:
                    continue
                total += 1
                if _ekey(url) not in have[f]:
                    miss[f].append(f"{sec.get('key')}/{pf.get('platform')}")
    n = sum(len(v) for v in miss.values())
    if n:
        parts = [f"{f.split('_')[0]} {len(v)}개({', '.join(sorted(set(v))[:3])})" for f, v in miss.items() if v]
        add("warn", "⑦ 넘겨주기 · 브리프 카드 → 한국어 설명", f"브리프 {b.get('week')} 카드 영상 {total}개 중 설명 없는 것 {n}개 — {' · '.join(parts)} → 키워드(설명 작업)")
    else:
        add("ok", "⑦ 넘겨주기 · 브리프 카드 → 한국어 설명", f"브리프 {b.get('week')} 카드 영상 {total}개 모두 설명 있음")


def _ig_personal_wait(add, now):
    """읽기목록의 IG 개인 계정 중, 넣은 지 3시간이 지났는데 최근 이틀 instagram_personal 파일에 한 번도 안 나온 곳 → bad(검사 직원이 비서 2 에게 읽기 요청)"""
    now = now.replace(tzinfo=None)  # 시각은 한국 시각 · 파일 시각(시간대 없음)과 빼기 위해(12/8 TypeError 고침)
    items = (json.loads(READLIST.read_text(encoding="utf-8")).get("items") or []) if READLIST.exists() else []
    pers = [i for i in items if i.get("platform") == "instagram" and i.get("personal")]
    if not pers:
        return
    read = set()
    for d in (now.date(), now.date() - timedelta(days=1)):
        f = MX / f"instagram_personal_{d.isoformat()}.json"
        if f.exists():
            try:
                for a in json.loads(f.read_text(encoding="utf-8")).get("accounts") or []:
                    read.add(str(a.get("username") or "").lower())
            except Exception:
                pass
    def handle(u):
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", u or "")
        return m.group(1).lower() if m else ""
    wait = []
    for i in pers:
        h = handle(i.get("url"))
        if not h or h in read:
            continue
        added = str(i.get("added_at") or i.get("added") or "")
        try:
            t0 = datetime.fromisoformat(added[:19]) if len(added) > 10 else datetime.fromisoformat(added + "T00:00:00")
        except ValueError:
            t0 = now
        if (now - t0) >= timedelta(hours=3):
            wait.append(h)
    # 12/21: 하루 상한(12곳)을 이미 채운 날은 '내일로 미룸'이 정상이에요 — 검사 직원이 다시 읽어 달라고 요청하면 계정 정지 위험(12/21 13시 회차에서 그 요청이 실제로 나갔음)
    today_n = 0
    try:
        tf = MX / f"instagram_personal_{now.date().isoformat()}.json"
        if tf.exists():
            today_n = len(json.loads(tf.read_text(encoding="utf-8")).get("accounts") or [])
    except Exception:
        pass
    if wait and today_n >= 12:
        add("warn", "⑦ 넘겨주기 · IG 개인 계정 대기 → 부계정 읽기", f"{len(wait)}곳 대기 — 오늘 이미 {today_n}곳을 읽어 하루 상한(12)을 채웠어요 → 내일 9시 회차에 읽어요(오늘 다시 요청하지 않음 · 계정 정지 위험)")
        return
    if wait:
        add("bad", "⑦ 넘겨주기 · IG 개인 계정 대기 → 부계정 읽기", f"{len(wait)}곳이 '대기'인데 부계정 읽기 파일에 없어요({', '.join(wait[:5])}{' …' if len(wait) > 5 else ''}) → 비서 2 에게 IG 개인 계정 읽기 요청(instagram_personal_읽는법.md)")
    else:
        add("ok", "⑦ 넘겨주기 · IG 개인 계정 대기 → 부계정 읽기", f"대기 {len(pers)}곳 모두 최근 이틀 안에 읽음(또는 넣은 지 3시간 안)")
