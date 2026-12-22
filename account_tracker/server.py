"""계정 추적 화면 서버 (http://localhost:8790 · 내 맥에서만 열림)

- web/ 폴더를 그대로 보여 줘요(예전 python3 -m http.server 와 같음).
- /api/auto : 페이지를 열 때마다 자동 추천 후보를 다시 계산(로컬 파일만 · 비용 0).
              새로 들어온 채널이나 오늘 아직 안 모은 자동 추천 채널이 있으면, 뒤에서 수집(하루 300단위 상한 · search.list 안 씀)하고
              끝나면 web/report.json 을 다시 만들어요.
- /api/auto/pin · /api/auto/remove : 고정 · 빼기(뺀 채널은 다시 넣지 않음)
실행: python3 server.py   (수집.command 가 꺼져 있으면 켜 줘요 · 자동 실행은 총괄 세션이 launchd 로 등록)

잠금(2026-12-07 · 사이트 묶음 통합 · youtube_downloader/server.py 방식 그대로):
- 공통 비밀번호는 맥 키체인(계정 keyword-rank · 서비스 trend-keyword-rank)에서 시작할 때 한 번 읽어 메모리에만 둬요(출력 X).
  못 읽으면 ACCOUNT_TRACKER_PASSWORD 환경 변수, 그것도 없으면 아무것도 열지 않아요(잠금 화면만).
- 로그인 없이 열리는 건 화면 껍데기(index.html · 자료 없음)뿐. report.json · /api/* 는 로그인 쿠키가 있어야 해요(localhost 도 같음).
- /login 시도 제한: 주소별 10분 5번 틀리면 15분 · 전체 10분 30번이면 15분. 프록시(Tailscale Funnel) 뒤에서는 X-Forwarded-For 마지막 값.
- Host · Origin 은 localhost · 127.0.0.1 · macbook-pro.tail7096fd.ts.net(:8443) 만. 127.0.0.1 에만 묶어 두고 Funnel 이 넘겨줘요.
"""
import gzip
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import collect
import discover
import sources
import instagram
import tiktok
import tt_tags
import tt_wide
import thumbs
import taste
import learnlog
from yt import YT, scrub
import peek

HERE = Path(__file__).resolve().parent
PORT = 8790
LOCK = threading.Lock()          # 계산 · 수집이 겹치지 않게
JOB = {"running": False, "msg": None, "done_at": None, "result": None}
LEARN = {}   # 화면에서 넣은 채널 학습 작업: id -> {state, step, msg, ...}
ADD_LOCK = threading.Lock()  # 주소 넣기(검사 · channels.txt 쓰기 · 작업 시작)가 동시에 겹치지 않게


def _prune_learn(keep=30):
    """끝난 학습 작업 기록은 최근 것만 남김(계속 쌓이지 않게)"""
    done = [k for k, v in LEARN.items() if v.get("state") != "running"]
    for k in done[:-keep] if len(done) > keep else []:
        LEARN.pop(k, None)
FUNNEL_HOST = "macbook-pro.tail7096fd.ts.net"
FUNNEL_PORTS = {"", "8443"}
COOKIE = "atrk"
PUBLIC = {"/", "/index.html"}  # 로그인 없이 열리는 것(자료 없는 화면 껍데기)
ICONS = {"/favicon.ico": ("favicon.ico", "image/x-icon"), "/favicon-32.png": ("favicon-32.png", "image/png"),  # 탭 아이콘(12/15 · 로그인 전에도 · 정해진 이름만)
         "/icon-192.png": ("icon-192.png", "image/png"), "/apple-touch-icon-180.png": ("apple-touch-icon-180.png", "image/png"),
         "/apple-touch-icon.png": ("apple-touch-icon-180.png", "image/png")}


def shared_password():
    """공통 비밀번호(youtube_downloader/server.py 와 같은 방식) · 값은 어디에도 출력하지 않아요."""
    try:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", "keyword-rank",
                            "-s", "trend-keyword-rank", "-w"], capture_output=True, text=True, timeout=15)
        v = r.stdout.strip("\r\n")
        if r.returncode == 0 and v:
            if re.fullmatch(r"[0-9a-fA-F]{16,}", v) and len(v) % 2 == 0:
                try:
                    v = bytes.fromhex(v).decode("utf-8")
                except (ValueError, UnicodeDecodeError):
                    pass
            return v, "키체인"
        print("경고: 키체인에서 공통 비밀번호를 읽지 못했어요. ACCOUNT_TRACKER_PASSWORD 로 대신해요.", flush=True)
    except Exception:
        print("경고: 키체인 확인 중 문제가 났어요. ACCOUNT_TRACKER_PASSWORD 로 대신해요.", flush=True)
    return os.environ.get("ACCOUNT_TRACKER_PASSWORD", ""), "환경변수"


PASSWORD, PASSWORD_SOURCE = shared_password()
TOKEN = secrets.token_hex(24)   # 서버를 켤 때마다 새로(다시 켜면 화면이 저장된 비밀번호로 저절로 다시 로그인)
SITE_ORIGINS = {"https://ghscontents.pages.dev", "https://trend-dashboard-df3.pages.dev"}  # 🏠 채널 학습 칸(대시보드)만 · 12/8 총괄 · 사용자 결정
SITE_PATHS = {"/api/learn_from_site", "/api/learn", "/api/learn_peek", "/api/ig_play"}  # learn_peek = 이름 바로 확인(12/8) · ig_play = IG 창 안 재생(12/21)
OPS_ORIGIN = "https://ghs-status.pages.dev"   # 자동 작업 현황 화면의 '다시 하기'(12/21 총괄) · 이 출처는 /api/ops_rerun 한 길에만(학습 길에는 안 엶)
OPS_PATH = "/api/ops_rerun"
OPS_RERUN = HERE.parent / "ops_check" / "rerun.py"   # 허용 목록 · 이름 → 미리 정한 명령은 rerun.py 가 맡음
OPS_JOB_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")  # 앞이 '-' 인 이름(옵션 모양)은 받지 않음
OPS_IP_PER_MIN = 6       # 접속자마다 분당(비밀번호 확인 전에 셈 · 틀린 시도도 셈)
OPS_ALL_PER_MIN = 12     # 전체 실행 분당(비밀번호 맞은 것만 셈 · 남이 일부러 막지 못하게)
OPS_HITS = {}            # 접속자 → 최근 1분 시각들
OPS_RUNS = []            # 최근 1분 실행 시각(전체)
OPS_LOCK = threading.Lock()
OPS_SEM = threading.BoundedSemaphore(2)   # 한 번에 2개까지
OPS_ANSWER_PATH = "/api/ops_answer"       # 현황 화면 '내 답 필요' 대화창 → 맥(12/21 총괄 · 사용자 승인) · 같은 출처 · 같은 제한
OPS_ANSWER = HERE.parent / "ops_check" / "answer.py"   # 글 검사 · 길이 · 항목 확인 · 하루 상한은 answer.py 가 맡음
OPS_ANSWER_MAX = 4096                     # 본문 상한(넘으면 413)
OPS_ANSWER_ID_RE = re.compile(r"[0-9a-f]{8}")
OPS_ANSWER_HITS = {}
OPS_ANSWER_RUNS = []
OPS_PATHS = (OPS_PATH, OPS_ANSWER_PATH)


def _site_job(j):
    """학습 작업 → 🏠 이 값으로 나누는 모양(글을 뜯어 보지 않게 · 12/8 디자인 2판)
    status = ing|done|fail(예전 그대로) · state = ing|done|dup|wait|fail · step = check|learn · why(=reason) = gone|full|busy|None · plus(done 일 때)"""
    st = j.get("state")
    st5 = "ing" if st == "running" else "done" if st == "done" else (j.get("st5") or "fail")
    kind = j.get("kind")
    why = j.get("why") if st5 == "fail" else None
    out = {"status": {"running": "ing", "done": "done"}.get(st, "fail"), "state": st5, "step": j.get("stage") or "check",
           "why": why, "reason": why, "platform": kind, "tab": learnlog.TAB.get(kind), "name": j.get("title") or j.get("url"),
           "msg": j.get("msg") or j.get("step") or ""}
    if st5 == "done" and j.get("plus") is not None:
        out["plus"] = j["plus"]
    return out


def _r(obj, code=200):
    """_list_add 결과 (자료, 상태 코드) — 화면(쿠키) · 🏠(Bearer) 두 길이 같이 씀"""
    return obj, code


FAILS = {}                      # 주소 -> (틀린 횟수, 첫 실패 시각, 잠금 해제 시각) · 비밀번호 값은 저장하지 않음
FAILS_MAX = 5000
FAILS_LOCK = threading.Lock()   # 동시에 몰려온 시도도 한 번에 하나씩 세게                # 표 크기 상한(넘으면 지난 것부터 버림)
GLOBAL = [0, 0]                 # 전체 틀린 횟수(10분 창) · 막지 않고 느리게만 함(누가 일부러 전체를 잠그지 못하게)
SAFE_PATH = re.compile(r"/[A-Za-z0-9._/-]*")  # 경로에 % · ; · \ 같은 것이 있으면 거절


def host_allowed(hostport):
    """Host 또는 Origin 의 '이름[:포트]' 검사"""
    h, _, port = (hostport or "").rpartition(":") if (hostport or "").count(":") == 1 else (hostport or "", "", "")
    h = h.strip("[]").lower()
    if h in ("localhost", "127.0.0.1"):
        return True
    return h == FUNNEL_HOST and port in FUNNEL_PORTS


def conn():
    c = collect.open_db()
    c.execute("PRAGMA busy_timeout=30000")
    discover.ensure_tables(c)
    return c


def worker():
    """뒤에서: 이름만 아는 후보 확인 → 목록 맞추기 → 오늘 안 모은 채널 수집 → report.json 다시 만들기"""
    with LOCK:
        JOB.update(running=True, msg="자동 추천 채널 확인 · 수집 중")
        c = conn()
        try:
            res = discover.run(c, log=lambda s: None, fetch=False)
            if res["added"] or res["collected"]:
                JOB["msg"] = "화면 자료 다시 만드는 중"
                collect.rebuild(c)
            JOB["result"] = {k: (len(v) if isinstance(v, list) else v) for k, v in res.items()}
        except Exception as e:
            JOB["result"] = {"error": scrub(e)}
        finally:
            c.close()
            JOB.update(running=False, msg=None, done_at=datetime.now(discover.KST).isoformat(timespec="seconds"))


def _log_finish(c, J):
    """학습 기록(learn_log) 마무리 — 실패해도 학습 결과에는 영향 없게"""
    try:
        k = str(J.get("id") or "")
        k = k[3:] if k[:3] in ("tt:", "ig:") else k
        st = {"wait": "queued", "dup": "dup"}.get(J.get("st5")) or (J.get("state") if J.get("state") in ("done", "error") else "error")
        learnlog.finish(c, J.get("lid"), st,
                        J.get("msg"), J.get("title"), k or None)
    except Exception:
        pass
    _snap_soon()  # 12/21: 학습이 끝난 순간 보기 사본도(앞에서 화면 자료는 이미 다시 만듦)


def _pre(c, J, state, msg=None, name=None, key=None):
    """리포트를 다시 계산하기 '전에' 학습 결과를 기록(다시 계산한 리포트의 '최근 학습한 채널'에 바로 보이게)"""
    try:
        learnlog.finish(c, J.get("lid"), state, msg, name, key)
    except Exception:
        pass


def _star2():
    """지금 화면 자료(report.json)에서 ★★ 이상(stars ≥ 2) 영상 {(플랫폼, id)} — 학습 효과(plus) 비교용 · 어떤 문제든 None(학습 결과에는 영향 없게)"""
    try:
        return _star2_inner()
    except Exception:
        return None


def _star2_inner():
    r = json.loads(REPORT.read_text(encoding="utf-8"))
    out = set()
    for ch in r.get("channels") or []:
        pl = ch.get("platform") or "youtube"
        for key in ("videos", "hits"):
            for v in ch.get(key) or []:
                if (v.get("stars") or 0) >= 2 and v.get("id"):
                    out.add((pl, str(v["id"])))
    for src in ((r.get("monthly") or {}).get("data") or {}, (r.get("wide") or {}).get("data") or {}):
        for pl, months in src.items():
            for rows in (months or {}).values():
                for x in rows or []:
                    if (x.get("stars") or 0) >= 2 and x.get("id"):
                        out.add((pl, str(x["id"])))
    return out


def _plus(c, J, before):
    """학습 바로 뒤 다시 계산한 자료에서 새로 ★★ 이상이 된 영상 수 → J['plus'] · learn_log.plus"""
    try:
        _plus_inner(c, J, before)
    except Exception:
        pass


def _plus_inner(c, J, before):
    if before is None:
        return
    after = _star2()
    if after is None:
        return
    by = {}
    for pl, _id in after - before:
        by[pl] = by.get(pl, 0) + 1
    J["plus"] = sum(by.values())
    try:
        learnlog.set_plus(c, J.get("lid"), by)
    except Exception:
        pass


def learn(jid, url, parsed, own):
    """화면에서 넣은 YouTube 채널: 확인 → 최근 영상 → 분석 · 자동 추천 · 리포트 다시 계산 (search.list 안 씀)"""
    J = LEARN[jid]
    if LOCK.locked():
        J["step"] = "다른 작업이 끝나길 기다리는 중"
    with LOCK:
        c = conn()
        try:
            yt = YT(c, bucket="add")
            J["step"], J["stage"] = "YouTube 에서 채널 확인 중", "check"
            ch = collect.fetch_channel(yt, *parsed)
            if not ch:
                sources.remove_entry(url)
                return J.update(state="error", step=None, why="gone", msg="YouTube 에서 이 채널을 찾지 못했어요. 주소를 확인해 주세요(목록에서 뺐어요).")
            cid = ch["id"]
            dup = c.execute("SELECT title FROM channels WHERE channel_id=? AND active=1 AND entry NOT LIKE 'auto:%' AND entry<>?",
                            (cid, url)).fetchone()
            if dup:
                sources.remove_entry(url)
                return J.update(state="error", step=None, st5="dup", title=dup[0], msg=f"이미 목록에 있는 채널이에요('{dup[0]}' · 다른 주소로 적혀 있음).")
            order = [e for e, _p, _o in sources.read_channels()]
            sort = order.index(url) if url in order else len(order)
            J["step"], J["stage"], J["title"] = f"'{ch['snippet'].get('title')}' 최근 영상 모으는 중", "learn", ch["snippet"].get("title")
            got = collect.collect_one(c, yt, url, parsed, own, sort, known_id=cid)
            _pre(c, J, "done", f"최근 영상 {got[2]}개", got[1], cid)
            J["step"] = "분석 · 자동 추천 · 리포트 다시 계산 중"
            before = _star2()
            try:
                discover.sync(c, discover.compute(c)[0])  # 자동 추천에 있던 채널이면 '직접 추가'가 우선
            except Exception:
                pass
            collect.rebuild(c)
            _plus(c, J, before)
            yt.write_log("(화면에서 채널 추가)")
            J.update(state="done", step=None, id=cid, title=got[1], videos=got[2], units=sum(yt.run_units.values()),
                     msg=f"학습 완료: '{got[1]}' 최근 영상 {got[2]}개를 모으고 분석했어요({sum(yt.run_units.values())}단위).")
        except Exception as e:
            J.update(state="error", step=None, msg="학습 실패(목록에는 남겨 두고 다음 수집 때 다시 해요): " + scrub(e)[:200])
        finally:
            _log_finish(c, J)
            c.close()


def learn_tiktok(jid, url, handle):
    """화면에서 넣은 TikTok 계정: yt-dlp 로 바로 한 번 모으고 리포트 다시 계산(로그인 · 쿠키 X)"""
    J = LEARN[jid]
    if LOCK.locked():
        J["step"] = "다른 작업이 끝나길 기다리는 중"
    with LOCK:
        c = conn()
        try:
            J["step"], J["stage"] = f"TikTok {handle} 최근 영상 모으는 중(yt-dlp · 공개 정보)", "learn"
            t = tiktok.collect(c, only=[handle], force=True, log=lambda s: None)
            if handle in t["over"]:
                return J.update(state="error", step=None, why="full", msg=f"TikTok 계정은 {tiktok.TT_MAX_ACCOUNTS}개까지만 모아요(저장만 해 뒀어요).")
            if handle in t["ok"]:
                _t = c.execute("SELECT title FROM tt_accounts WHERE handle=?", (handle,)).fetchone()
                _pre(c, J, "done", None, _t[0] if _t else None, handle)
            else:
                _pre(c, J, "error", "TikTok 수집 실패(목록에는 남겨 두고 내일 다시 해요)", None, handle)
            J["step"] = "분석 · 리포트 다시 계산 중"
            before = _star2() if handle in t["ok"] else None
            collect.rebuild(c)
            _plus(c, J, before)
            if handle in t["ok"]:
                n = c.execute("SELECT COUNT(*) FROM tt_videos WHERE handle=?", (handle,)).fetchone()[0]
                title = c.execute("SELECT title FROM tt_accounts WHERE handle=?", (handle,)).fetchone()[0]
                J.update(state="done", step=None, id="tt:" + handle, title=title, videos=n,
                         msg=f"학습 완료: TikTok '{title}' 최근 영상 {n}개를 모으고 분석했어요(yt-dlp · 할당량 0).")
            else:
                err = c.execute("SELECT error FROM tt_accounts WHERE handle=?", (handle,)).fetchone()
                stt = c.execute("SELECT status FROM tt_accounts WHERE handle=?", (handle,)).fetchone()
                J["why"] = "gone" if stt and stt[0] in ("private", "novideo") else None
                J.update(state="error", step=None, msg="TikTok 수집 실패(목록에는 남겨 두고 내일 다시 해요): " + ((err and err[0]) or "")[:160])
        except Exception as e:
            J.update(state="error", step=None, msg="학습 실패(목록에는 남겨 두고 내일 다시 해요): " + scrub(e)[:200])
        finally:
            _log_finish(c, J)
            c.close()


def learn_instagram(jid, url, handle):
    """화면에서 넣은 Instagram 계정: Meta 공식 API(business_discovery)로 바로 한 번 모으고 리포트 다시 계산(비용 0)"""
    J = LEARN[jid]
    handle = handle.lower()
    if LOCK.locked():
        J["step"] = "다른 작업이 끝나길 기다리는 중"
    with LOCK:
        c = conn()
        try:
            J["step"], J["stage"] = f"Instagram {handle} 최근 게시물 모으는 중(Meta 공식 API)", "learn"
            t = instagram.collect(c, only=[handle], force=True, log=lambda s: None)
            if handle in t["over"]:
                return J.update(state="error", step=None, why="full", msg=f"Instagram 계정은 {instagram.IG_MAX_ACCOUNTS}개까지만 모아요(저장만 해 뒀어요).")
            if handle in t["ok"]:
                _t = c.execute("SELECT title FROM ig_accounts WHERE handle=?", (handle,)).fetchone()
                _pre(c, J, "done", None, _t[0] if _t else None, handle)
            else:
                _pre(c, J, "queued" if handle in t["notpro"] else "error", "개인 계정이거나 이름이 틀려 공식 도구로는 못 읽어요 · 비서 읽기 목록에 넣음(내일 9시 읽기부터 들어가요)" if handle in t["notpro"]
                     else "Instagram 수집 실패(목록에는 남겨 두고 내일 다시 해요)", None, handle)
            J["step"] = "분석 · 리포트 다시 계산 중"
            before = _star2() if handle in t["ok"] else None
            collect.rebuild(c)
            _plus(c, J, before)
            if handle in t["ok"]:
                n = c.execute("SELECT COUNT(*) FROM ig_media WHERE handle=?", (handle,)).fetchone()[0]
                title = c.execute("SELECT title FROM ig_accounts WHERE handle=?", (handle,)).fetchone()[0]
                J.update(state="done", step=None, id="ig:" + handle, title=title, videos=n,
                         msg=f"학습 완료: Instagram '{title}' 최근 게시물 {n}개를 모으고 분석했어요(Meta 공식 API · 비용 0).")
            elif handle in t["notpro"]:
                try:  # 개인 계정은 버리지 않고 비서 읽기 목록에(부계정 준비 뒤 내장 브라우저로 공개 프로필 읽기 · 12/8 총괄)
                    learnlog.queue_read("instagram", f"https://www.instagram.com/{handle}/", personal=True)
                except Exception:
                    pass
                J.update(state="error", step=None, st5="wait", msg="이 Instagram 계정은 못 읽어요. Instagram 공식 도구(Meta)는 '프로페셔널(비즈니스 · 크리에이터)' 계정만 "
                         "읽을 수 있는데, 이 계정은 개인 계정이거나 이름이 틀렸어요. 계정 주인이 프로페셔널로 바꾸기 전에는 모을 수 없어요"
                         "(목록에는 남겨 뒀어요). 대신 비서 읽기 목록에 넣어 뒀어요 — 내일 9시 읽기부터 들어가요(부계정으로 공개 릴스 화면을 읽어요).")
            else:
                err = c.execute("SELECT error FROM ig_accounts WHERE handle=?", (handle,)).fetchone()
                J.update(state="error", step=None, msg="Instagram 수집 실패(목록에는 남겨 두고 내일 다시 해요): " + instagram.scrub((err and err[0]) or "")[:160])
        except Exception as e:
            J.update(state="error", step=None, msg="학습 실패(목록에는 남겨 두고 내일 다시 해요): " + instagram.scrub(scrub(e))[:200])
        finally:
            _log_finish(c, J)
            c.close()


REPORT = HERE / "web" / "report.json"
_GZ = {"key": None, "body": None}
_GZ_LOCK = threading.Lock()


def report_gz():
    """report.json 을 gzip 으로(파일이 바뀔 때만 다시 압축 · 메모리에 하나만) — 채널 500곳이 되며 18MB 가 넘어서(2026-12-07)"""
    st = REPORT.stat()
    key = (st.st_mtime_ns, st.st_size)
    with _GZ_LOCK:
        if _GZ["key"] != key:
            _GZ["body"], _GZ["key"] = gzip.compress(REPORT.read_bytes(), compresslevel=6), key
        return _GZ["body"]


BRIEF_DIR = (Path(__file__).resolve().parent.parent / "weekly_brief").resolve()  # 주간 기획 브리프(키워드 랭킹 세션이 월요일에 씀 · 읽기만)
BRIEF_NAME = re.compile(r"(latest|[0-9]{4}-[0-9]{2}-[0-9]{2})")
BRIEF_MAX = 512 * 1024


def brief_payload(name):
    """주간 브리프 읽기 전용: 이름은 'latest' 또는 YYYY-MM-DD 만 · BRIEF_DIR 바로 안의 .md 만 · 512KB 까지"""
    dates = []
    try:
        if BRIEF_DIR.is_dir():
            dates = sorted({f.stem for f in BRIEF_DIR.iterdir() if f.suffix in (".md", ".json") and BRIEF_NAME.fullmatch(f.stem) and f.stem != "latest"},
                           reverse=True)[:60]
    except OSError:
        dates = []
    name = name or "latest"
    if not BRIEF_NAME.fullmatch(name):
        return {"error": "브리프 이름이 맞지 않아요.", "dates": dates}, 400
    cards = None  # 브리프 v2(카드 · 키워드 세션 latest.json · 12/8) — 있으면 함께
    try:
        jf = (BRIEF_DIR / f"{name}.json").resolve()
        if jf.parent == BRIEF_DIR and jf.suffix == ".json" and jf.is_file() and jf.stat().st_size <= BRIEF_MAX:
            d = json.loads(jf.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("version") == 2 and isinstance(d.get("sections"), list):
                cards = d
    except (OSError, ValueError):
        cards = None
    f = BRIEF_DIR / f"{name}.md"
    try:
        real = f.resolve()
        if real.parent != BRIEF_DIR or real.suffix != ".md" or not real.is_file():
            return {"name": name, "text": None, "cards": cards, "dates": dates}, 200
        with real.open("rb") as fh:
            raw = fh.read(BRIEF_MAX + 1)
        if len(raw) > BRIEF_MAX:
            return {"error": "브리프 파일이 너무 커요.", "dates": dates}, 413
        text = raw.decode("utf-8", errors="replace")
        upd = datetime.fromtimestamp(real.stat().st_mtime).isoformat(timespec="minutes")
    except OSError:
        return {"name": name, "text": None, "dates": dates}, 200
    return {"name": name, "file": real.name, "text": text, "cards": cards, "updated": upd, "dates": dates}, 200


BRIEF_THUMBS = (BRIEF_DIR / "thumbs").resolve()
BRIEF_THUMB_RE = re.compile(r"thumbs/([0-9A-Za-z_-]{4,64})\.(jpg|jpeg|png|webp)")
BRIEF_THUMB_MAX = 3 * 1024 * 1024


def brief_thumb(rel):
    """브리프 카드 썸네일(weekly_brief/thumbs/ 바로 안 · 그림 파일만 · 3MB 까지) → (bytes, type) 또는 None"""
    m = BRIEF_THUMB_RE.fullmatch(rel or "")
    if not m:
        return None
    try:
        real = (BRIEF_THUMBS / f"{m.group(1)}.{m.group(2)}").resolve()
        if real.parent != BRIEF_THUMBS or not real.is_file() or real.stat().st_size > BRIEF_THUMB_MAX:
            return None
        return real.read_bytes(), {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[m.group(2)]
    except OSError:
        return None


def media_thumb(rel):
    """맥에 받아 둔 TikTok · Instagram 표지 그림(data/thumbs/tt|ig/<id>.jpg · thumbs.py) → (bytes, type) 또는 None"""
    f = thumbs.path_of(rel)
    if not f:
        return None
    try:
        real = f.resolve()
        if real.parent != (thumbs.DIR / rel.split("/", 1)[0]).resolve() or not real.is_file() or real.stat().st_size > BRIEF_THUMB_MAX:
            return None
        return real.read_bytes(), "image/jpeg"
    except OSError:
        return None


def list_payload():
    c = conn()
    try:
        rows = {r[0]: r for r in c.execute(
            "SELECT entry, channel_id, title, thumb, status, error, (SELECT MAX(date) FROM channel_daily d WHERE d.channel_id=ch.channel_id) "
            "FROM channels ch WHERE entry NOT LIKE 'auto:%'")}
    finally:
        c.close()
    items = []
    for x in sources.read_list():
        r = rows.get(x["entry"])
        if x["platform"] == "tiktok":
            p = sources.platform(x["entry"])
            c2 = conn()
            try:
                x["status"] = tiktok.status_of(c2, p[1]) if p else "주소 확인 필요"
                t = c2.execute("SELECT title FROM tt_accounts WHERE handle=?", (p[1],)).fetchone() if p else None
                x["title"] = t[0] if t and t[0] else None
                x["id"] = "tt:" + p[1] if p else None
            finally:
                c2.close()
            x["source_note"] = tiktok.SOURCE_NOTE
        elif x["platform"] == "instagram":
            p = sources.platform(x["entry"])
            c2 = conn()
            try:
                h = p[1].lower() if p else None
                x["status"] = instagram.status_of(c2, h) if h else "주소 확인 필요"
                t = c2.execute("SELECT title FROM ig_accounts WHERE handle=?", (h,)).fetchone() if h else None
                x["title"] = t[0] if t and t[0] else None
                x["id"] = "ig:" + h if h else None
            finally:
                c2.close()
            x["source_note"] = instagram.SOURCE_NOTE
        elif r:
            x.update(id=r[1], title=r[2], thumb=r[3], collected=r[6], status="수집 실패 · 다음 수집 때 다시" if r[4] == "error" else "학습됨")
        else:
            x["status"] = "아직 학습 전"
        items.append(x)
    running = [dict(v, job=k) for k, v in LEARN.items() if v["state"] == "running"]
    return {"items": items, "max": sources.LIST_MAX, "count": len(items), "running": running}


def needs_work(c, yc):
    if discover.auto_used(c) + 1 > discover.AUTO_DAILY_UNITS:
        return False
    day = discover.now_kst().strftime("%Y-%m-%d")
    due = c.execute("""SELECT COUNT(*) FROM auto_recs a WHERE state='on' AND NOT EXISTS
        (SELECT 1 FROM channel_daily d WHERE d.channel_id=a.channel_id AND d.date=?)""", (day,)).fetchone()[0]
    return due > 0 or bool(discover.need_vids(c, yc))  # 이름만 아는 후보 · 유아(madeForKids) 판정이 아직 없는 후보


class H(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        return host_allowed(self.headers.get("Host", ""))

    def _origin_ok(self):
        o = self.headers.get("Origin")
        if not o:
            return True
        oh = urlsplit(o).netloc
        return host_allowed(oh) and oh.lower() == (self.headers.get("Host") or "").lower()

    def _authed(self):
        if not PASSWORD:
            return False  # 비밀번호가 없으면 아무것도 열지 않음
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and hmac.compare_digest(v.encode("utf-8", "replace"), TOKEN.encode()):
                return True
        return False

    def end_headers(self):
        o = getattr(self, "_cors", None)
        if o in SITE_ORIGINS or (o == OPS_ORIGIN and urlsplit(self.path or "").path in OPS_PATHS):  # 🏠 학습 길 · 현황 '다시 하기' 한 길의 응답에만(정확한 출처 하나 · 쿠키는 받지 않음)
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if not getattr(self, "_cached", False):  # 그림(/api/thumb · brief_thumb)만 자체 Cache-Control(private) · 나머지는 no-store
            self.send_header("Cache-Control", "no-store")
        self._cached = False
        super().end_headers()

    def list_directory(self, path):  # 폴더 목록은 보여 주지 않음
        self._json({"error": "없는 주소예요."}, 404)
        return None

    def _index(self):
        """로그인 전에 주는 유일한 파일: 자료 없는 화면 껍데기(web/index.html) · 파일 시스템 경로를 요청에서 만들지 않음"""
        b = (HERE / "web" / "index.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _icon(self, name, ctype):
        """탭 아이콘: 정해진 표(ICONS)의 이름만 web/ 에서 · 요청 경로로 파일 경로를 만들지 않음"""
        try:
            b = (HERE / "web" / name).read_bytes()
        except OSError:
            return self._json({"error": "없는 주소예요."}, 404)
        self._cached = True
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(b)

    def _path(self):
        """요청 경로(쿼리 뺌). 수상한 글자 · '..' 가 있으면 None"""
        path = urlsplit(self.path).path
        if not SAFE_PATH.fullmatch(path) or "/../" in path + "/" or "//" in path:
            return None
        return path

    def _client_ip(self):
        ip = self.client_address[0]
        if ip == "127.0.0.1":  # Funnel(프록시)을 거쳐 온 요청: 프록시가 덧붙인 실제 접속자 주소 · 앞쪽은 조작 가능해서 마지막 값만 믿음
            hops = [x.strip() for x in (self.headers.get("X-Forwarded-For") or "").split(",") if x.strip()]
            ip = hops[-1] if hops else ip
        return ip

    def _site_origin(self):
        """🏠 채널 학습 칸이 보낸 요청이면 그 Origin(정확히 두 곳 중 하나), 아니면 None"""
        o = self.headers.get("Origin") or ""
        return o if o in SITE_ORIGINS else None

    def _bearer(self):
        """Authorization: Bearer <공통 비밀번호> 확인 · 로그인과 같은 시도 제한(같은 FAILS 표) · 값은 어디에도 남기지 않음.
        반환 None(통과) 또는 (오류 자료, 코드)"""
        auth = self.headers.get("Authorization") or ""
        given = auth[7:] if auth[:7].lower() == "bearer " else ""
        ip = self._client_ip()
        with FAILS_LOCK:
            now = time.time()
            cnt, first, locked_until = FAILS.get(ip, (0, 0, 0))
            if now < locked_until:
                return {"ok": False, "error": "비밀번호를 너무 많이 틀렸어요. 15분 뒤에 다시 해 주세요."}, 429
            ok = bool(PASSWORD) and 0 < len(given) <= 200 and hmac.compare_digest(given.encode("utf-8", "replace"), PASSWORD.encode())
            if ok:
                FAILS.pop(ip, None)
                return None
            self._record_fail(ip, now, cnt, first)
        time.sleep(2 if GLOBAL[0] >= 30 else 1)
        return {"ok": False, "error": "비밀번호가 맞지 않아요." if PASSWORD else "서버에 비밀번호가 설정되지 않았어요."}, 401

    def do_OPTIONS(self):
        """CORS 미리 묻기: 🏠 두 출처 · 학습 두 길만"""
        self._cors = None
        path = urlsplit(self.path or "").path
        if path in OPS_PATHS:  # 현황 화면 '다시 하기' · '내 답 필요': 그 출처 하나만 · POST 만
            if not self._host_ok() or (self.headers.get("Origin") or "") != OPS_ORIGIN:
                return self._json({"error": "허용되지 않는 접속입니다."}, 403)
            self._cors = OPS_ORIGIN
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "POST")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        o = self._site_origin()
        if not self._host_ok() or not o or path not in SITE_PATHS:
            return self._json({"error": "허용되지 않는 접속입니다."}, 403)
        self._cors = o
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "POST, GET")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _site_learn(self):
        """POST /api/learn_from_site {url, platform?} — 🏠 채널 학습 칸(대시보드)에서 바로 넣기. 안에서는 화면의 '주소 넣기'(_list_add)를 그대로 씀
        (상한 · 한 번에 하나 같음 · 우리 팀 표시는 없음). 반환 {ok, id?, kind, name?, msg?} 또는 {ok:false, error}"""
        o = self._site_origin()
        if not self._host_ok() or not o:
            return self._json({"ok": False, "error": "허용되지 않는 접속입니다."}, 403)
        self._cors = o
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json({"ok": False, "error": "형식이 맞지 않아요."}, 400)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > 4000:
            return self._json({"ok": False, "error": "요청 크기가 맞지 않아요."}, 400)
        try:
            self.connection.settimeout(30)  # 느리게 보내는 요청이 줄을 오래 붙잡지 않게
            raw = self.rfile.read(n) if n else b""
        except OSError:
            return self._json({"ok": False, "error": "요청을 다 받지 못했어요."}, 400)
        bad = self._bearer()
        if bad:
            return self._json(*bad)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("url"), str):
            return self._json({"ok": False, "error": "주소를 넣어 주세요."}, 400)
        return self._json(*_learn_body(body))

    def _site_ig_play(self):
        """POST /api/ig_play {url} — 대시보드 미리보기 창에서 IG 릴스를 창 안에서 재생(12/21). 출처 · Bearer · 시도 제한은 /api/learn_from_site 와 같음"""
        o = self._site_origin()
        if not self._host_ok() or not o:
            return self._json({"ok": False, "error": "허용되지 않는 접속입니다."}, 403)
        self._cors = o
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json({"ok": False, "error": "형식이 맞지 않아요."}, 400)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > 1000:
            return self._json({"ok": False, "error": "요청 크기가 맞지 않아요."}, 400)
        try:
            self.connection.settimeout(30)
            raw = self.rfile.read(n) if n else b""
        except OSError:
            return self._json({"ok": False, "error": "요청을 다 받지 못했어요."}, 400)
        bad = self._bearer()
        if bad:
            return self._json(*bad)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("url"), str):
            return self._json({"ok": False, "why": "notfound", "error": "주소를 넣어 주세요."}, 400)
        return self._json(*_ig_play(body["url"]))

    def _ops_gate(self, max_len, too_big, hits_map, runs):
        """현황 화면 두 길 공통: 출처 하나 · JSON · 크기 · 접속자 분당 6(비밀번호 확인 전) · Bearer · 전체 분당 12(맞은 것만)
        → (body dict, None) 또는 (None, (응답, 코드))"""
        if not self._host_ok() or (self.headers.get("Origin") or "") != OPS_ORIGIN:
            return None, ({"ok": False, "error": "허용되지 않는 접속입니다."}, 403)
        self._cors = OPS_ORIGIN
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return None, ({"ok": False, "error": "형식이 맞지 않아요."}, 400)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            return None, ({"ok": False, "error": "요청 크기가 맞지 않아요."}, 400)
        if n > max_len:
            return None, ({"ok": False, "error": "글이 너무 길어요."}, too_big)
        try:
            self.connection.settimeout(30)
            raw = self.rfile.read(n) if n else b""
        except OSError:
            return None, ({"ok": False, "error": "요청을 다 받지 못했어요."}, 400)
        ip = self._client_ip()
        with OPS_LOCK:
            now = time.time()
            for k in [k for k, v in hits_map.items() if not v or now - v[-1] >= 60]:
                hits_map.pop(k, None)
            hits = [t for t in hits_map.get(ip, []) if now - t < 60]
            if len(hits) >= OPS_IP_PER_MIN:
                return None, ({"ok": False, "msg": "너무 자주 눌렀어요. 1분 뒤에 다시 눌러 주세요."}, 429)
            if len(hits_map) < 5000:
                hits_map[ip] = hits + [now]
        bad = self._bearer()
        if bad:
            return None, bad
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return None, ({"ok": False, "msg": "요청 형식이 맞지 않아요."}, 400)
        with OPS_LOCK:
            now = time.time()
            runs[:] = [t for t in runs if now - t < 60]
            if len(runs) >= OPS_ALL_PER_MIN:
                return None, ({"ok": False, "msg": "지금 요청이 많아요. 1분 뒤에 다시 눌러 주세요."}, 429)
            runs.append(now)
        return body, None

    def _ops_rerun(self):
        """POST /api/ops_rerun {job} — 자동 작업 현황 화면(ghs-status.pages.dev)의 '다시 하기'(12/21 총괄).
        출처 하나 · Bearer(같은 시도 제한) · 접속자 분당 6 · 전체 분당 12 · job 은 이름 모양만 보고 허용 목록은 rerun.py 가 확인"""
        body, bad = self._ops_gate(500, 400, OPS_HITS, OPS_RUNS)
        if bad:
            return self._json(*bad)
        job = body.get("job")
        if not isinstance(job, str) or not OPS_JOB_RE.fullmatch(job):
            return self._json({"ok": False, "msg": "알 수 없는 작업이에요."}, 400)
        res = _ops_rerun_run(job)
        print(f"ops_rerun {job} → {res.get('state') or ('ok' if res.get('ok') else 'fail')}", flush=True)  # 이름 · 결과만
        return self._json(res)

    def _ops_answer(self):
        """POST /api/ops_answer {id, text} — 현황 화면 '내 답 필요' 대화창(12/21 총괄 · 사용자 승인).
        _ops_rerun 과 같은 출처 · 인증 · 제한 · 본문 4KB(넘으면 413) · 글은 표준입력으로만 answer.py submit 에 넘김"""
        body, bad = self._ops_gate(OPS_ANSWER_MAX, 413, OPS_ANSWER_HITS, OPS_ANSWER_RUNS)
        if bad:
            return self._json(*bad)
        iid, text = body.get("id"), body.get("text")
        if not isinstance(iid, str) or not OPS_ANSWER_ID_RE.fullmatch(iid) or not isinstance(text, str):
            return self._json({"ok": False, "msg": "항목 번호가 맞지 않아요."}, 400)
        res = _ops_answer_run(iid, text)
        print(f"ops_answer {iid} → {'ok' if res.get('ok') else 'fail'}", flush=True)  # 항목 id · 결과만(글 · 비밀번호 X)
        return self._json(res, 200 if res.get("ok") else 400)

    def _site_peek(self):
        """GET /api/learn_peek?url= (🏠 · Bearer · 두 출처만) → {ok, platform, url, name, handle, thumb, followers, from, note}"""
        self._cors = self._site_origin()
        if not self._host_ok() or not self._cors:
            self._cors = None
            return self._json({"ok": False, "error": "허용되지 않는 접속입니다."}, 403)
        bad = self._bearer()
        if bad:
            return self._json(*bad)
        q = parse_qs(urlsplit(self.path).query).get("url") or [""]
        entry = q[0].strip() if len(q) == 1 else ""
        if not entry or len(entry) > 300:
            return self._json({"ok": False, "error": "주소를 넣어 주세요(300자까지)."}, 400)
        c = conn()
        try:
            d, code = peek.peek(c, entry)
        finally:
            c.close()
        return self._json(d, code)

    def _site_learn_status(self):
        """GET /api/learn?id= (🏠 · Bearer) → {status: ing|done|fail, msg, name}"""
        self._cors = self._site_origin()
        if not self._host_ok() or not self._cors:
            self._cors = None
            return self._json({"ok": False, "error": "허용되지 않는 접속입니다."}, 403)
        bad = self._bearer()
        if bad:
            return self._json(*bad)
        j = LEARN.get((parse_qs(urlsplit(self.path).query).get("id") or [""])[0])
        if not j:
            return self._json({"status": "fail", "state": "fail", "step": "check", "why": None, "reason": None,
                               "msg": "작업을 찾을 수 없어요(서버가 다시 켜졌을 수 있어요)."}, 404)
        return self._json(_site_job(j))

    def _login(self):
        if self._authed():  # 이미 로그인된 브라우저는 시도 제한과 상관없이 통과
            return self._json({"ok": True})
        ip = self._client_ip()
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > 4000:
                return self._json({"error": "잘못된 요청이에요."}, 400)
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self._json({"error": "잘못된 요청이에요."}, 400)
        with FAILS_LOCK:
            now = time.time()
            cnt, first, locked_until = FAILS.get(ip, (0, 0, 0))
            if now < locked_until:
                return self._json({"error": "너무 많이 틀렸어요. 15분 뒤에 다시 시도해 주세요."}, 429)
            ok = bool(PASSWORD) and hmac.compare_digest(str(data.get("password", "")).encode(), PASSWORD.encode())
            if ok:
                FAILS.pop(ip, None)
            else:
                self._record_fail(ip, now, cnt, first)
        if ok:
            b = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", f"{COOKIE}={TOKEN}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000"
                             + ("; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""))
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        time.sleep(2 if GLOBAL[0] >= 30 else 1)  # 전체가 많이 틀리면 더 느리게(막지는 않음 · 맞는 비밀번호는 바로 통과)
        return self._json({"error": "비밀번호가 틀렸어요." if PASSWORD else "서버에 비밀번호가 설정되지 않아 열 수 없어요."}, 401)

    def _record_fail(self, ip, now, cnt, first):
        """틀린 시도: 값은 어디에도 기록하지 않고 횟수만 셈(FAILS_LOCK 안에서 부름)"""
        if now - GLOBAL[1] > 600:
            GLOBAL[0], GLOBAL[1] = 0, now
        GLOBAL[0] += 1
        if now - first > 600:
            cnt, first = 0, now
        cnt += 1
        if ip not in FAILS and len(FAILS) >= FAILS_MAX:  # 표가 너무 커지지 않게: 끝난 것 → 오래된 것 순으로 버림
            for k in [k for k, v in FAILS.items() if v[2] < now and now - v[1] > 600]:
                FAILS.pop(k, None)
            while len(FAILS) >= FAILS_MAX:
                FAILS.pop(next(iter(FAILS)))
        FAILS[ip] = (0, now, now + 900) if cnt >= 5 else (cnt, first, 0)

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_HEAD(self):
        return self._json({"error": "없는 주소예요."}, 405)

    def do_GET(self):
        try:
            return self._do_GET()
        except sqlite3.OperationalError as e:  # 12/18 · 위와 같음
            if not _locked(e):
                raise
            print("DB 잠김 → 503 busy (GET)", flush=True)
            return self._json(BUSY, 503)

    def _do_GET(self):
        self._cors = None
        if urlsplit(self.path or "").path == "/api/learn" and self.headers.get("Origin") and self.headers.get("Authorization"):
            return self._site_learn_status()  # 🏠 채널 학습 칸이 상태 읽기(Bearer · 두 출처만)
        if urlsplit(self.path or "").path == "/api/learn_peek":
            return self._site_peek()  # 🏠 이름 바로 확인(Bearer · 두 출처만 · 12/8)
        if not self._host_ok():
            return self._json({"error": "허용되지 않는 접속입니다."}, 403)
        path = self._path()
        if path is None:
            return self._json({"error": "없는 주소예요."}, 404)
        if path in ICONS:
            return self._icon(*ICONS[path])
        if not self._authed():
            if path in PUBLIC:
                return self._index()  # 자료 없는 화면 껍데기 → 화면이 공통 잠금(trendLock)을 띄움 · super().do_GET() 은 절대 안 부름
            return self._json({"error": "로그인이 필요해요."}, 401)
        if path == "/api/auto":
            try:
                st = discover.refresh_sources()
                with LOCK if not JOB["running"] else _Nop():
                    c = conn()
                    try:
                        yc, tc, st2 = discover.compute(c)
                        if not JOB["running"]:
                            discover.sync(c, yc)
                        p = discover.payload(c, yc, tc, {**st, **st2})
                        try:  # TikTok 넓게 모으기 계정(tt_wide.py · 12/8)
                            p["tt_wide"] = {"items": tt_wide.listing(c), "status": tt_wide.status(c), "similar": tt_wide.similar(c)}
                        except Exception as e:
                            p["tt_wide"] = {"items": [], "status": None, "error": scrub(e)}
                        try:  # 인스타 내 저장 새것에서 찾은 계정(ig_mysave.py · 맥 서버에서만 · 사본 X · 12/8)
                            import ig_mysave
                            p["ig_mysave"] = ig_mysave.candidates(c)
                        except Exception:
                            p["ig_mysave"] = {"items": [], "status": None}
                        start = not JOB["running"] and needs_work(c, yc)
                    finally:
                        c.close()
                if start:
                    JOB.update(running=True, msg="자동 추천 채널 확인 · 수집 중")
                    threading.Thread(target=worker, daemon=True).start()
                p["job"] = dict(JOB)
                return self._json(p)
            except Exception as e:
                return self._json({"error": scrub(e)}, 500)
        if path == "/api/job":
            return self._json(dict(JOB))
        if path == "/api/yt_gate":  # 유튜브 문지기 쉬는 중인지(화면 띠 · 읽기만 · 세 칸만 · 12/21)
            try:
                import scene_ai
                return self._json(scene_ai.gate_band())
            except Exception:  # noqa: BLE001
                return self._json({"cooldown": False, "minutes_left": 0, "until": 0})
        if path == "/api/list":
            return self._json(list_payload())
        if path == "/api/learn":
            j = LEARN.get((parse_qs(urlsplit(self.path).query).get("id") or [""])[0])
            if j:
                j = {k: v for k, v in j.items() if k != "lid"}
                j["status"] = {"running": "ing", "done": "done"}.get(j.get("state"), "fail")
            return self._json(j or {"state": "error", "status": "fail", "msg": "작업을 찾을 수 없어요."}, 200 if j else 404)
        if path == "/report.json" and "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
            try:
                b = report_gz()
            except OSError:
                return self._json({"error": "자료가 아직 없어요."}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return None
        if path == "/api/brief":
            d, code = brief_payload((parse_qs(urlsplit(self.path).query).get("name") or [""])[0])
            return self._json(d, code)
        if path in ("/api/brief_thumb", "/api/thumb"):
            f = (parse_qs(urlsplit(self.path).query).get("f") or [""])[0]
            t = brief_thumb(f) if path == "/api/brief_thumb" else media_thumb(f)
            if not t:
                return self._json({"error": "없는 그림이에요."}, 404)
            self.send_response(200)
            self.send_header("Content-Type", t[1])
            self.send_header("Content-Length", str(len(t[0])))
            self.send_header("Cache-Control", "private, max-age=3600")
            self._cached = True
            self.end_headers()
            self.wfile.write(t[0])
            return None
        return super().do_GET()

    def _html(self, text, code=200):
        b = ('<!doctype html><meta charset="utf-8"><title>계정 추적 받기</title><p id="r">' + text + "</p>").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _tt_ingest(self):
        """TikTok 넓게 모으기 받기(2026-12-08 · tt_tags.py): 내장 브라우저의 tiktok.com 페이지가 폼 POST 로 보낸 해시태그 영상 목록.
        이 맥 안에서 직접 온 요청만(127.0.0.1 · Funnel 거친 요청 거절) · Origin 은 https://www.tiktok.com 만 · 일회용 키 · 크기 제한.
        로그인 쿠키 대신 키로 확인해요(TikTok 페이지에는 우리 쿠키가 없음). 응답은 글자만(스크립트 없음)."""
        hd = self.headers
        local = (self.client_address[0] == "127.0.0.1" and (hd.get("Host") or "") == f"127.0.0.1:{PORT}"
                 and not any(hd.get(x) for x in ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded", "Via"))
                 and not any(k.lower().startswith("tailscale-") for k in hd.keys()))
        if not local or hd.get("Origin") != "https://www.tiktok.com":
            return self._html("허용되지 않는 접속이에요.", 403)
        if not (hd.get("Content-Type") or "").startswith("application/x-www-form-urlencoded"):
            return self._html("형식이 맞지 않아요.", 400)
        try:
            n = int(hd.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n <= 0 or n > tt_tags.MAX_BODY:
            return self._html("크기가 맞지 않아요.", 413)
        try:
            self.connection.settimeout(30)  # 약속한 크기보다 덜 보내고 붙잡고 있는 요청 끊기
            form = parse_qs(self.rfile.read(n).decode("utf-8", "strict"), max_num_fields=4, strict_parsing=True)
        except (ValueError, UnicodeDecodeError, OSError):
            return self._html("형식이 맞지 않아요.", 400)
        key, payload = form.get("key") or [], form.get("payload") or []
        # 키가 오면 키로 · 키 칸이 없으면 맥에서 연 '키 없는 창'(open-alltime · 전체 기간 묶음만 · 3시간)일 때만(12/14)
        if len(payload) != 1 or len(key) > 1 or not (tt_tags.key_ok(key[0]) if key else tt_tags.window_open()):
            return self._html("받기 키가 맞지 않거나 지났어요.", 403)
        try:
            data = json.loads(payload[0])
            with LOCK:
                got, tags = tt_tags.ingest(data)
        except (ValueError, TypeError, RecursionError):
            return self._html("자료를 읽지 못했어요.", 400)
        except Exception as e:
            return self._html("저장하지 못했어요: " + type(e).__name__, 500)
        return self._html(f"받았어요 · 태그 {tags}개 · 영상 {got}개")

    def do_POST(self):
        try:
            return self._do_POST()
        except sqlite3.OperationalError as e:  # 12/18: DB 가 오래 잠겨도 연결을 끊지 않고 503 {"busy": true} 로 답함(화면이 '맥이 잠들어'로 오해하지 않게)
            if not _locked(e):
                raise
            print("DB 잠김 → 503 busy (POST)", flush=True)
            return self._json(BUSY, 503)

    def _do_POST(self):
        self._cors = None
        if (self.path or "").split("?")[0] == "/api/tt_ingest":
            return self._tt_ingest()
        if urlsplit(self.path or "").path == "/api/learn_from_site":
            return self._site_learn()  # 🏠 채널 학습 칸(대시보드 두 출처 · Bearer · 시도 제한) · 12/8
        if urlsplit(self.path or "").path == "/api/ig_play":
            return self._site_ig_play()  # IG 창 안 재생 주소(대시보드 두 출처 · Bearer · 시도 제한) · 12/21
        if urlsplit(self.path or "").path == OPS_ANSWER_PATH:
            return self._ops_answer()  # 현황 화면 '내 답 필요' 대화창(ghs-status 한 출처 · Bearer · 시도 제한) · 12/21
        if urlsplit(self.path or "").path == OPS_PATH:
            return self._ops_rerun()  # 현황 화면 '다시 하기'(ghs-status 한 출처 · Bearer · 시도 제한) · 12/21  # IG 창 안 재생 주소(대시보드 두 출처 · Bearer · 시도 제한) · 12/21
        if not self._host_ok() or not self._origin_ok():
            return self._json({"error": "허용되지 않는 접속입니다."}, 403)
        path = self._path()
        if path is None:
            return self._json({"error": "없는 주소예요."}, 404)
        if path == "/login":
            return self._login()
        if not self._authed():
            return self._json({"error": "로그인이 필요해요."}, 401)
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self._json({"error": "형식이 맞지 않아요."}, 400)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > 4000:
                return self._json({"error": "요청 크기가 맞지 않아요."}, 400)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                return self._json({"error": "형식이 맞지 않아요."}, 400)
            self.path = path  # 아래 비교는 쿼리 없는 깨끗한 경로로
            if path.startswith("/api/list/"):
                return self._list_post(body)
            if path == "/api/taste/vote":  # 👍 우리 취향(taste.py · ⑥ · 로그인 뒤만 · 맥 DB 에만 · 12/8) — 영상 글은 화면이 보낸 것 대신 맥 DB 에서 찾음
                pl, vid, on = body.get("platform"), body.get("id"), body.get("on")
                if not isinstance(pl, str) or not isinstance(vid, str) or not isinstance(on, bool):
                    return self._json({"error": "형식이 맞지 않아요."}, 400)
                with LOCK:
                    c = conn()
                    try:
                        ok = taste.vote(c, pl, vid, on)
                    finally:
                        c.close()
                return self._json({"ok": True} if ok else {"error": "이 맥 기록에 없는 영상이에요."}, 200 if ok else 404)
            if path == "/api/ref":  # 🎬 레퍼런스 영상 넣기(12/15 · 영상 학습 순환 1단계 · 로그인 뒤만 · 공개 YouTube · TikTok 주소만 · 메모 200자)
                import scene_ai
                url, memo = body.get("url"), body.get("memo", "")
                if not isinstance(url, str) or not isinstance(memo, str) or len(url) > 400:
                    return self._json({"error": "형식이 맞지 않아요."}, 400)
                with LOCK:
                    c = conn()
                    try:
                        res = scene_ai.add_ref(c, url, memo)
                    finally:
                        c.close()
                if not res.get("ok"):
                    return self._json({"error": res.get("error") or "넣지 못했어요."}, 400)
                _ref_kick()
                _snap_soon(rebuild=True)  # 12/21: 넣은 순간 '분석 기다림' 줄이 보기 사본에도
                return self._json({"ok": True, "platform": res["platform"], "id": res["video_id"], "memo": res["memo"]})
            if path == "/api/wide/tt":  # TikTok 넓게 모으기 계정 빼기 · 다시 넣기(tt_wide.py · 로그인 뒤만 · 12/8)
                h, on = body.get("handle"), body.get("active")
                if not isinstance(h, str) or not isinstance(on, bool):
                    return self._json({"error": "형식이 맞지 않아요."}, 400)
                with LOCK:
                    c = conn()
                    try:
                        ok = tt_wide.set_active(c, h, on)
                        if not ok and on and body.get("add") is True:  # ④ 닮은 계정 후보에서 '넓게 모음에 넣기'
                            ok = tt_wide.add_similar(c, h, "닮은 계정 추천에서 넣음")
                    finally:
                        c.close()
                return self._json({"ok": True} if ok else {"error": "목록에 없는 계정이에요."}, 200 if ok else 404)
            if path == "/api/suggest":  # 추천 후보 [추가] · [빼기] · [되돌리기](suggest.py · 로그인 뒤만 · 12/8) — 주소는 화면이 보낸 것 대신 id 로 다시 만듦
                import suggest
                pl, key, act = body.get("platform"), body.get("id"), body.get("action")
                if act not in ("add", "dismiss", "undo") or not suggest.valid_key(pl, key):
                    return self._json({"error": "형식이 맞지 않아요."}, 400)
                if act == "add":
                    if not ADD_LOCK.acquire(blocking=False):
                        return self._json({"error": "다른 주소를 넣는 중이에요. 잠시 뒤 다시 해 주세요."}, 409)
                    try:
                        _prune_learn()
                        res, code = self._list_add(suggest.canon_url(pl, key), {})
                    finally:
                        ADD_LOCK.release()
                    if code == 200 and res.get("ok"):
                        c = conn()
                        try:
                            suggest.set_state(c, pl, key, "added", "추천 후보에서 추가")
                        finally:
                            c.close()
                    return self._json(res, code)
                c = conn()
                try:
                    if act == "dismiss":
                        suggest.set_state(c, pl, key, "dismissed", "사람이 뺌")
                    else:
                        suggest.ensure(c)
                        c.execute("DELETE FROM suggest_state WHERE platform=? AND id=? AND state='dismissed'", (pl, key))  # 7일 시험 기록은 안 지움
                        c.commit()
                finally:
                    c.close()
                return self._json({"ok": True})
            cid = str(body.get("id") or "")
            if not cid.startswith("UC") or len(cid) != 24:
                return self._json({"error": "채널 id 가 맞지 않아요."}, 400)
            with LOCK:
                c = conn()
                try:
                    if self.path == "/api/auto/pin":
                        discover.set_pin(c, cid, bool(body.get("pinned")))
                    elif self.path == "/api/auto/unkids":
                        discover.unkids(c, cid)
                    elif self.path == "/api/auto/remove":
                        discover.remove(c, cid)
                        collect.rebuild(c)  # 채널 목록에서도 바로 빠지게
                    else:
                        return self._json({"error": "없는 주소"}, 404)
                finally:
                    c.close()
            return self._json({"ok": True})
        except Exception as e:
            return self._json({"error": scrub(e)}, 500)


    def _list_post(self, body):
        """화면의 '채널 · 계정 주소 넣기' · 빼기 · 우리 팀 표시 (한 번에 하나)"""
        entry = str(body.get("url") or body.get("entry") or "").strip()
        if not entry or len(entry) > 300:
            return self._json({"error": "주소를 넣어 주세요."}, 400)
        if self.path == "/api/list/add":
            try:  # 옛 주소 · 짧은 주소 바꾸기는 잠금 밖에서(보안 점검 12/8 · 오래 붙잡지 않게)
                entry = sources.resolve(entry)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            if not ADD_LOCK.acquire(blocking=False):
                return self._json({"error": "다른 주소를 넣는 중이에요. 잠시 뒤 다시 해 주세요."}, 409)
            try:
                _prune_learn()
                return self._json(*self._list_add(entry, body))
            finally:
                ADD_LOCK.release()
        with ADD_LOCK:  # channels.txt 고치기가 넣기와 겹치지 않게
            return self._list_change(entry, body)

    def _list_add(self, entry, body):
        """주소 넣기(ADD_LOCK 안에서) → 검사 · 저장 · 학습 시작"""
        if any(v["state"] == "running" for v in LEARN.values()):
            return _r({"error": "앞에 넣은 채널을 학습하는 중이에요. 끝나면 하나씩 넣어 주세요."}, 409)
        try:  # /c/ · /user/ · 옛 맞춤 주소 · vt.tiktok 짧은 주소 → 알아보는 모양으로(12/8 · yt-dlp · 할당량 0)
            entry = sources.resolve(entry)
        except ValueError as e:
            return _r({"error": str(e)}, 400)
        p = sources.platform(entry)
        if p and p[0] in ("bilibili", "douyin"):  # API 안 씀 → 비서 읽기 목록(market_ext/읽기목록.json)에만
            try:
                new, msg = learnlog.queue_read(p[0], p[1])
            except ValueError as e:
                return _r({"error": str(e)}, 400)
            if p[1].startswith(("https://b23.tv/", "https://v.douyin.com/")):  # 짧은 공유 주소는 우리가 열지 않음(규칙)
                msg = "짧은 주소 · 비서가 열어 원래 주소로 바꿔요 · " + msg
            if new:
                c = conn()
                try:
                    learnlog.start(c, p[0], p[1], p[1], state="queued", msg=msg)
                finally:
                    c.close()
                _snap_soon(rebuild=True)  # 12/21: '대기' 줄이 보기 사본에도 바로
            return _r({"ok": True, "kind": p[0], "url": p[1], "queued": True, "new": new, "msg": msg})
        if p and p[0] == "tiktok" and sum(1 for x in sources.read_others() if x["platform"] == "tiktok") >= tiktok.TT_MAX_ACCOUNTS:
            return _r({"error": f"TikTok 계정은 {tiktok.TT_MAX_ACCOUNTS}개까지예요. 안 보는 계정을 먼저 빼 주세요."}, 400)
        if p and p[0] == "instagram" and sum(1 for x in sources.read_others() if x["platform"] == "instagram") >= instagram.IG_MAX_ACCOUNTS:
            return _r({"error": f"Instagram 계정은 {instagram.IG_MAX_ACCOUNTS}개까지예요. 안 보는 계정을 먼저 빼 주세요."}, 400)
        try:
            kind, url, val = sources.add_entry(entry, bool(body.get("own")), str(body.get("memo") or ""))
        except ValueError as e:
            return _r({"error": str(e)}, 400)
        lid = None
        try:
            c = conn()
            try:
                lid = learnlog.start(c, kind, url, val if isinstance(val, str) else val[1], own=bool(body.get("own")))
            finally:
                c.close()
        except Exception:
            pass
        if kind in ("tiktok", "instagram"):
            jid = secrets.token_hex(6)
            LEARN[jid] = {"state": "running", "step": "시작", "url": url, "msg": None, "lid": lid, "kind": kind}
            threading.Thread(target=learn_tiktok if kind == "tiktok" else learn_instagram, args=(jid, url, val), daemon=True).start()
            return _r({"ok": True, "kind": kind, "url": url, "job": jid})
        jid = secrets.token_hex(6)
        LEARN[jid] = {"state": "running", "step": "시작", "url": url, "msg": None, "lid": lid, "kind": kind}
        threading.Thread(target=learn, args=(jid, url, val, bool(body.get("own"))), daemon=True).start()
        return _r({"ok": True, "kind": kind, "url": url, "job": jid})

    def _list_change(self, entry, body):
        known = {x["entry"]: x for x in sources.read_list()}
        x = known.get(entry)
        if not x:
            return self._json({"error": "목록에 없는 주소예요."}, 404)
        if x["source"] == "sheet":
            return self._json({"error": "구글 시트에서 온 주소예요. 시트에서 고쳐 주세요."}, 400)
        with LOCK:
            c = conn()
            try:
                tiktok.ensure_tables(c)
                instagram.ensure_tables(c)
                if self.path == "/api/list/remove":
                    sources.remove_entry(entry)
                    c.execute("UPDATE channels SET active=0 WHERE entry=?", (entry,))
                    c.execute("UPDATE tt_accounts SET active=0 WHERE entry=?", (entry,))  # 모아 둔 기록은 남김
                    c.execute("UPDATE ig_accounts SET active=0 WHERE entry=?", (entry,))
                elif self.path == "/api/list/own":
                    own = bool(body.get("own"))
                    sources.set_own(entry, own)
                    c.execute("UPDATE channels SET own=? WHERE entry=?", (int(own), entry))
                    c.execute("UPDATE tt_accounts SET own=? WHERE entry=?", (int(own), entry))
                    c.execute("UPDATE ig_accounts SET own=? WHERE entry=?", (int(own), entry))
                else:
                    return self._json({"error": "없는 주소"}, 404)
                c.commit()
                if x["platform"] in ("youtube", "tiktok", "instagram"):
                    collect.rebuild(c)
            finally:
                c.close()
        return self._json({"ok": True})


class _Nop:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


MARKET_DIR = HERE.parent / "market_ext"
WATCH_RE = re.compile(r"(?:instagram_personal|bilibili|douyin|my_lists|my_lists_base)_\d{4}-\d{2}-\d{2}\.json")
WATCH_EVERY = 90  # 초


REF_BUSY = threading.Lock()


META_SEM = threading.BoundedSemaphore(2)  # 음악 확인(yt-dlp 정보) 동시 상한(12/16)


BUSY_MSG = "맥이 잠깐 다른 저장을 하느라 바빠요. 30초쯤 뒤 다시 눌러 주세요(넣은 것은 그대로예요)."
BUSY = {"ok": False, "busy": True, "error": BUSY_MSG, "msg": BUSY_MSG, "status": "busy", "state": "busy", "step": "send", "why": "busy", "reason": "busy"}  # 12/18 · 503 형식(대시보드와 약속)


def _locked(e):
    return isinstance(e, sqlite3.OperationalError) and ("locked" in str(e) or "busy" in str(e))


def _retry_db(fn, tries=3, wait=2.0):
    """DB 가 잠겨 있으면 잠깐 쉬고 다시(12/18 · 30초 기다림 × tries) · 그래도 잠겨 있으면 마지막 오류를 그대로 올림"""
    for i in range(tries):
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if not _locked(e) or i == tries - 1:
                raise
            time.sleep(wait)


def _ref_queue_later():
    """줄에 넣어 둔 참고 영상을 1분 뒤 넣고 분석 시작(12/18 · 잠금이 풀린 뒤)"""
    def work():
        time.sleep(60)
        try:
            with LOCK:
                c = conn()
                try:
                    import scene_ai
                    n = scene_ai.drain_queue(c)
                finally:
                    c.close()
            if n:
                _ref_kick()
        except Exception as e:  # noqa: BLE001  못 넣으면 30분 회차(snapshot_deploy)가 다시
            print(f"참고 영상 줄 넣기 실패({type(e).__name__})", flush=True)
    threading.Thread(target=work, daemon=True).start()


def _pair(d, code=200):
    return d, code


def _ops_rerun_run(job):
    """ops_check/rerun.py <job> 를 shell 없이 · 최소 환경으로 돌리고 마지막 JSON 한 줄의 ok · msg · state 만 돌려줌"""
    fail = {"ok": False, "msg": "맥에서 실행하지 못했어요"}
    if not OPS_SEM.acquire(blocking=False):
        return {"ok": False, "msg": "다른 요청을 처리하는 중이에요. 잠시 뒤에 다시 눌러 주세요."}
    try:
        r = subprocess.run(["/opt/homebrew/bin/python3", "-B", str(OPS_RERUN), job], capture_output=True, text=True,
                           errors="replace", timeout=45, cwd=str(HERE.parent), stdin=subprocess.DEVNULL,
                           env={"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"})
        lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
        d = json.loads(lines[-1]) if lines else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return fail
    finally:
        OPS_SEM.release()
    if not isinstance(d, dict) or not isinstance(d.get("ok"), bool) or not isinstance(d.get("msg"), str):
        return fail
    out = {"ok": d["ok"], "msg": d["msg"][:300]}
    if isinstance(d.get("state"), str) and re.fullmatch(r"[a-z_]{1,20}", d["state"]):
        out["state"] = d["state"]
    return out


def _ops_answer_run(iid, text):
    """ops_check/answer.py submit 에 {id, text} 를 표준입력으로(명령줄 · shell X) 넘기고 마지막 JSON 한 줄의 ok · msg · n 만 돌려줌"""
    fail = {"ok": False, "msg": "맥에서 접수하지 못했어요"}
    if not OPS_SEM.acquire(blocking=False):
        return {"ok": False, "msg": "다른 요청을 처리하는 중이에요. 잠시 뒤에 다시 보내 주세요."}
    try:
        r = subprocess.run(["/opt/homebrew/bin/python3", "-B", str(OPS_ANSWER), "submit"], capture_output=True, text=True,
                           errors="replace", timeout=30, cwd=str(HERE.parent),
                           input=json.dumps({"id": iid, "text": text}, ensure_ascii=False),
                           env={"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"})
        lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
        d = json.loads(lines[-1]) if lines else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return fail
    finally:
        OPS_SEM.release()
    if not isinstance(d, dict) or not isinstance(d.get("ok"), bool) or not isinstance(d.get("msg"), str):
        return fail
    out = {"ok": d["ok"], "msg": d["msg"][:300]}
    if isinstance(d.get("n"), int) and not isinstance(d.get("n"), bool):
        out["n"] = d["n"]
    return out


IG_PLAY_RE = re.compile(r"https://(?:www\.)?instagram\.com/(?:[A-Za-z0-9._]{1,30}/)?(?:reel|reels|p|tv)/([A-Za-z0-9_-]{5,40})/?")  # 계정/ 붙은 모양도(우리 자료) · yt-dlp 에는 코드로 다시 만든 주소만
IG_PLAY_CDN = (".cdninstagram.com", ".fbcdn.net")
IG_PLAY_SEM = threading.BoundedSemaphore(2)   # 한 번에 yt-dlp 2개까지
IG_PLAY_CACHE = {}                            # shortcode → (시각, (자료, 코드)) · 10분
IG_PLAY_HITS = []                             # 최근 1분 yt-dlp 실행 시각(전체)
IG_PLAY_LOCK = threading.Lock()
IG_PLAY_PER_MIN = 20
IG_PLAY_TTL = 600
IG_PLAY_CNT = {}                              # 결과별 횟수(로그는 이것만 · 주소 · src 는 안 남김)
YTDLP_BIN = "/opt/homebrew/bin/yt-dlp"


def _ig_play_src_ok(u):
    if not isinstance(u, str) or len(u) > 4000 or any(ch in u for ch in "\\ \t\r\n@"):
        return False  # 브라우저와 파이썬이 다르게 읽는 글자(\\ 등)는 통째로 거부(보안 점검 12/21)
    try:
        sp = urlsplit(u)
        h = (sp.hostname or "").lower()
        port = sp.port
    except ValueError:
        return False
    return (sp.scheme == "https" and not sp.username and not sp.password and port in (None, 443)
            and re.fullmatch(r"[a-z0-9.-]+", h) is not None and any(h.endswith(d) for d in IG_PLAY_CDN))


def _ig_play_why(err):
    e = (err or "").lower()
    if any(w in e for w in ("429", "too many", "rate limit", "rate-limit", "temporarily blocked")):
        return "blocked"
    if any(w in e for w in ("private", "login", "log in", "age", "restricted", "cookies", "not accessible")):
        return "private"
    if any(w in e for w in ("404", "not found", "does not exist", "unavailable", "removed")):
        return "notfound"
    return "blocked"


def _ig_play(url):
    """공개 Instagram 릴스 → 직접 재생 mp4 주소(12/21 총괄 · 사용자 지시 · 로그인 · 쿠키 없음 · API 0) → (자료, 코드)
    {ok:true, src, w, h, dur, exp} | {ok:false, why:'private|notfound|busy|blocked'}"""
    m = IG_PLAY_RE.fullmatch(url.strip()) if isinstance(url, str) and len(url) <= 300 else None
    if not m:
        return {"ok": False, "why": "notfound", "error": "Instagram 릴스 주소만 돼요."}, 400
    code = m.group(1)
    now = time.time()
    with IG_PLAY_LOCK:
        for k in [k for k, (t, _r) in IG_PLAY_CACHE.items() if now - t > IG_PLAY_TTL]:
            IG_PLAY_CACHE.pop(k, None)
        hit = IG_PLAY_CACHE.get(code)
        if hit:
            d, c = hit[1]
            if not d.get("ok") or not d.get("exp") or d["exp"] - now > 300:  # 곧 만료될 주소는 다시 받음
                return d, c
        IG_PLAY_HITS[:] = [t for t in IG_PLAY_HITS if now - t < 60]
        if len(IG_PLAY_HITS) >= IG_PLAY_PER_MIN:
            return {"ok": False, "why": "busy", "error": "잠깐 뒤 다시 눌러 주세요."}, 429
        IG_PLAY_HITS.append(now)
    if not IG_PLAY_SEM.acquire(blocking=False):
        return {"ok": False, "why": "busy", "error": "잠깐 뒤 다시 눌러 주세요."}, 429
    try:
        canon = f"https://www.instagram.com/reel/{code}/"
        env = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8"}
        try:
            r = subprocess.run([YTDLP_BIN, "--no-config", "--no-cache-dir", "--no-playlist", "--no-warnings", "--ignore-no-formats-error",
                                "-J", "-f", "best[ext=mp4]/best", "--", canon],
                               capture_output=True, text=True, errors="replace", timeout=25, env=env, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):  # OSError: yt-dlp 갱신 중 등(보안 점검 12/21)
            res = ({"ok": False, "why": "blocked", "error": "잠깐 뒤 다시 눌러 주세요."}, 504)
        else:
            info = None
            if r.returncode == 0:
                try:
                    info = json.loads(r.stdout or "null")
                except ValueError:
                    info = None
            src = (info or {}).get("url") if isinstance(info, dict) else None
            if isinstance(src, str) and _ig_play_src_ok(src):
                fid = info.get("format_id")
                fl = info.get("formats") if isinstance(info.get("formats"), list) else []
                f0 = next((f for f in fl if isinstance(f, dict) and f.get("format_id") == fid), {})
                num = (lambda v: v if isinstance(v, (int, float)) and v > 0 else None)
                exp = None
                try:
                    exp = int((parse_qs(urlsplit(src).query).get("oe") or [""])[0], 16)
                except ValueError:
                    exp = None
                res = ({"ok": True, "src": src, "w": num(info.get("width") or f0.get("width")), "h": num(info.get("height") or f0.get("height")),
                        "dur": num(info.get("duration") or f0.get("duration")), "exp": exp}, 200)
            elif r.returncode == 0:
                res = ({"ok": False, "why": "private", "error": "재생할 수 있는 공개 영상을 못 찾았어요."}, 403)
            else:
                why = _ig_play_why(r.stderr)
                res = ({"ok": False, "why": why, "error": {"private": "비공개 · 로그인이 필요한 영상이에요.", "notfound": "없는 영상이에요.",
                                                         "blocked": "Instagram 이 잠깐 막았어요. 나중에 다시 해 주세요."}[why]},
                       {"private": 403, "notfound": 404, "blocked": 502}[why])
    finally:
        IG_PLAY_SEM.release()
    with IG_PLAY_LOCK:
        if res[0].get("ok") or res[0].get("why") in ("private", "notfound"):
            IG_PLAY_CACHE[code] = (time.time(), res)
            while len(IG_PLAY_CACHE) > 300:
                IG_PLAY_CACHE.pop(next(iter(IG_PLAY_CACHE)), None)
        k = "ok" if res[0].get("ok") else res[0].get("why")
        IG_PLAY_CNT[k] = IG_PLAY_CNT.get(k, 0) + 1
        cnt = " · ".join(f"{a} {b}" for a, b in sorted(IG_PLAY_CNT.items()))
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] IG 재생 주소 · {k} (서버 켠 뒤 누적: {cnt})", flush=True)
    return res


def _learn_body(body):
    """주소 하나 넣기 본체(🏠 학습 칸 · 접수함 같이 씀 · 12/20) → (자료, 코드)"""
    entry = body["url"].strip()
    if not entry or len(entry) > 300:
        return _pair({"ok": False, "error": "주소를 넣어 주세요(300자까지)."}, 400)
    import scene_ai
    if not scene_ai.norm_url(entry):
        try:  # 짧은 주소 · 옛 주소 → 알아보는 모양으로(12/8)
            entry = sources.resolve(entry)
        except ValueError as e:
            if not re.search(r"(?:youtube\.com/(?:shorts/|watch)|youtu\.be/|tiktok\.com/@[^/]+/video/)", entry):
                return _pair({"ok": False, "error": str(e), "msg": str(e), "status": "fail", "state": "fail", "step": "send", "why": None,
                                   "reason": None, "platform": None, "tab": None}, 400)
    if scene_ai.norm_url(entry):  # 🎬 영상 주소 = 레퍼런스로 넣기(12/15 · 사용자 지시 · 같은 칸에서 채널 · 영상 둘 다) · 메모는 선택 200자
        memo = body.get("memo", "")
        if not isinstance(memo, str):
            memo = ""
        hint = body.get("kind_hint") if body.get("kind_hint") in ("music", "video") else None  # 12/16 · 화면에서 '음악' · '영상으로' · 없음 = 자동
        def _add():
            with LOCK:
                c = conn()
                try:
                    return scene_ai.add_ref(c, entry, memo, hint)
                finally:
                    c.close()
        try:
            res = _retry_db(_add, tries=2, wait=1.0)
        except sqlite3.OperationalError as e:
            if not _locked(e):
                raise
            q = scene_ai.queue_ref(entry, memo, hint)  # 12/18: 잠겨도 끊기지 않게 · 파일 줄에 받아 두고 1분 뒤 · 30분 회차가 넣음
            if not q:
                return _pair(BUSY, 503)
            _ref_queue_later()
            m = "✓ 참고 영상을 받았어요. 맥이 잠깐 바빠서 줄에 넣어 뒀고, 1분쯤 뒤 목록에 들어가 분석을 시작해요."
            return _pair({"ok": True, "kind": "ref", "ref": True, "queued": True, "media": None, "platform": scene_ai.platform_of(q), "tab": None,
                               "id": scene_ai.vid_of(q), "name": q, "memo": memo[:200], "status": "done", "state": "wait", "step": "learn",
                               "why": None, "reason": None, "msg": m}, 202)
        if not res.get("ok"):
            e = res.get("error") or "넣지 못했어요."
            return _pair({"ok": False, "error": e, "msg": e, "status": "fail", "state": "fail", "step": "send", "why": None, "reason": None,
                               "platform": None, "tab": None, "kind": "ref"}, 400)
        mus = None
        if res.get("ok") and hint != "video" and (res["platform"] == "youtube" or hint == "music"):  # 음악인지 바로 확인(yt-dlp 정보만 · 무료 · 20초 안 · 12/16)
            info = None
            if META_SEM.acquire(blocking=False):  # 동시에 2개까지(넘치면 뒤 회차가 확인 · 보안 점검 12/16)
                try:
                    info = scene_ai.meta(res["url"], timeout=20)
                finally:
                    META_SEM.release()
            if info:
                with LOCK:
                    c = conn()
                    try:
                        mus = scene_ai.music_check(c, res["platform"], res["video_id"], res["url"], info=info)
                    except Exception:
                        mus = None
                    finally:
                        c.close()
        _snap_soon(rebuild=True)  # 12/21: 넣은 순간(음악 · 영상 둘 다) 보기 사본에도
        if mus and mus.get("music"):
            m = f"✓ 음악 레퍼런스로 넣었어요 · {mus['song']} — {mus['artist']}" + ("" if mus.get("new") else " (이미 있던 곡)")
            return _pair({"ok": True, "kind": "ref", "ref": True, "media": "music", "song": mus["song"], "artist": mus["artist"],
                               "platform": res["platform"], "tab": None, "id": res["video_id"], "name": res["url"], "memo": res["memo"],
                               "status": "done", "state": "done", "step": "learn", "why": None, "reason": None, "msg": m})
        _ref_kick()
        m = "✓ 레퍼런스(참고 영상)로 넣었어요. 맥이 몇 분 안에 영상을 보고 장르 · 첫 3초 장면 · 시청자 반응을 정리해요(직접 넣은 참고 영상은 하루 40개까지)."
        if res["platform"] == "instagram":  # 12/16 · Instagram 릴스(로그인 없이 받기 · 못 받으면 다음 읽기 때 · 올린 계정도 채널 학습)
            m = ("✓ Instagram 릴스를 참고 영상으로 받았어요. 맥이 몇 분 안에 영상을 보고 장르 · 첫 3초 장면을 정리하고, 올린 계정도 채널 학습에 넣어요"
                 "(직접 넣은 참고 영상은 하루 40개까지 · 로그인 없이 못 받으면 '다음 읽기 때 봐요'로 기다려요).")
        return _pair({"ok": True, "kind": "ref", "ref": True, "media": "video" if (mus or hint == "video") else None, "platform": res["platform"], "tab": None, "id": res["video_id"],
                           "name": res["url"], "memo": res["memo"], "status": "done", "state": "wait", "step": "learn", "why": None,
                           "reason": None, "msg": m})
    p = sources.platform(entry)
    kind = p[0] if p else None
    base = {"platform": kind, "tab": learnlog.TAB.get(kind)}
    if not ADD_LOCK.acquire(blocking=False):
        err = "다른 주소를 넣는 중이에요. 잠시 뒤 다시 해 주세요."
        return _pair({"ok": False, "error": err, "msg": err, "status": "fail", "state": "fail", "step": "send", "why": "busy", "reason": "busy", **base}, 409)
    try:
        _prune_learn()
        d, code = H._list_add(None, entry, {"own": False})
    finally:
        ADD_LOCK.release()
    if d.get("error"):
        e = d["error"]
        st5 = "dup" if "이미 목록에 있는" in e else "fail"
        why = None if st5 == "dup" else "busy" if code == 409 else "full" if "까지예요" in e or "까지만" in e else None
        return _pair({"ok": False, "error": e, "msg": e, "status": "fail", "state": st5, "step": "send", "why": why, "reason": why, **base}, code)
    out = {"ok": True, "kind": d.get("kind"), "name": d.get("url"), "platform": d.get("kind"), "tab": learnlog.TAB.get(d.get("kind"))}
    if d.get("job"):
        out.update(id=d["job"], status="ing", state="ing", step="check", why=None, reason=None,
                   msg={"tiktok": "학습 중… TikTok 최근 영상 모으는 중(1분쯤)", "instagram": "학습 중… Instagram 최근 게시물 모으는 중(몇 초)"}.get(
                       d.get("kind"), "학습 중… YouTube 에서 채널 확인 중"))
    else:  # 빌리빌리 · 도우인 → 읽기 목록(새로 = wait · 이미 = dup)
        st5 = "wait" if d.get("new") else "dup"
        out.update(status="done" if st5 == "wait" else "fail", state=st5, step="learn", why=None, reason=None, msg=d.get("msg") or "저장했어요.")
    return _pair(out, code)


INBOX_TRIES = {}  # 접수함 id → 예외 횟수(5번이면 실패로 닫음 · 같은 것이 계속 걸리지 않게)


def _inbox_once(tok):
    """접수함 한 회차(12/20 · 접수함_자료형식.md '맥 쪽 처리 규칙') → 건수 dict | None(가져올 것 없음 · 아직 배포 전)"""
    import inbox
    items = inbox.fetch(PASSWORD, tok)
    if not items:
        return None
    done = inbox.done_ids()
    cnt = {"넣음": 0, "이미": 0, "실패": 0, "남김": 0, "못 읽음": 0}
    for it in items:
        iid = it["id"]
        if iid in done:  # 넣었는데 지우기만 못 한 것
            inbox.delete(tok, iid)
            continue
        obj = it.get("obj") if it.get("ok") else None
        url = obj.get("url") if isinstance(obj, dict) else None
        if not isinstance(url, str) or not url.strip() or len(url) > 300:
            inbox.mark_done(iid, "bad")
            inbox.delete(tok, iid)
            cnt["못 읽음"] += 1
            continue
        memo = obj.get("memo") if isinstance(obj.get("memo"), str) else ""
        hint = obj.get("kind_hint") if obj.get("kind_hint") in ("music", "video") else None
        try:
            d, code = _learn_body({"url": url, "memo": memo[:200], "kind_hint": hint})
        except Exception as e:  # noqa: BLE001  DB 잠김 등 → 남겨 두고 다음 회차(5번 넘게 같은 것이 걸리면 실패로)
            INBOX_TRIES[iid] = INBOX_TRIES.get(iid, 0) + 1
            if _locked(e) or INBOX_TRIES[iid] < 5:
                cnt["남김"] += 1
                continue
            d, code = {"ok": False, "error": f"넣는 중 문제가 났어요({type(e).__name__})"}, 500
        if code in (409, 429, 503) or d.get("busy") or d.get("why") in ("busy", "full"):
            cnt["남김"] += 1  # 다른 학습 중 · 바쁨 · 하루 상한 → 나중에 됨
            continue
        if d.get("ok"):
            res = "queued" if d.get("queued") else "ok"
            cnt["넣음"] += 1
            try:  # 12/20 '최근 학습' · '최근 참고 영상'에 접수함 표시(via='inbox')
                with LOCK:
                    c = conn()
                    try:
                        if d.get("kind") == "ref" and d.get("platform") and d.get("id"):
                            c.execute("UPDATE video_seed SET via='inbox' WHERE platform=? AND video_id=?", (d["platform"], d["id"]))
                        elif d.get("name"):
                            c.execute("UPDATE learn_log SET via='inbox' WHERE id=(SELECT MAX(id) FROM learn_log WHERE url=? AND at>=?)",
                                      (d["name"], (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")))
                        c.commit()
                    finally:
                        c.close()
            except Exception:  # noqa: BLE001  표시만 못 함
                pass
        elif d.get("state") == "dup":
            res = "dup"
            cnt["이미"] += 1
        else:
            res = "fail"
            cnt["실패"] += 1
            try:  # 학습 기록에 실패로 남김(화면 '최근 학습'에 보임)
                p = sources.platform(url.strip())
                with LOCK:
                    c = conn()
                    try:
                        learnlog.start(c, (p[0] if p else d.get("platform")) or "unknown", url.strip()[:300], (p[1] if p else url.strip())[:300],
                                       state="error", msg="접수함 · " + str(d.get("error") or "넣지 못했어요")[:200], via="inbox")
                    finally:
                        c.close()
            except Exception:  # noqa: BLE001
                pass
        inbox.mark_done(iid, res)
        INBOX_TRIES.pop(iid, None)
        inbox.delete(tok, iid)
    return cnt


def _inbox_loop():
    """2분마다(켜고 20초 뒤 1번) 접수함 가져오기 · account_tracker/inbox.off 가 있으면 쉼 · 로그는 건수만"""
    import inbox
    time.sleep(20)
    tok = inbox.token(PASSWORD)
    while True:
        if not (HERE / "inbox.off").exists():
            try:
                cnt = _inbox_once(tok)
                if cnt and any(cnt.values()):
                    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 접수함 · " + " · ".join(f"{k} {v}" for k, v in cnt.items() if v), flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 접수함 가져오기 실패({type(e).__name__})", flush=True)
        time.sleep(120)


SNAP = {"t": None, "rebuild": False}
SNAP_LOCK = threading.Lock()


def _snap_now():
    """보기 사본 한 번 더(12/21 총괄): '한 번 더' 표시를 먼저 남기고 launchd 로 시작 — 이미 도는 중이면 그 회차가 끝날 때 다시 돎"""
    try:
        import snapshot_deploy
        snapshot_deploy.request()
    except Exception:
        pass
    try:
        subprocess.run(["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/com.ghs.account-tracker-snapshot"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    except Exception:
        pass


def _snap_soon(rebuild=False, delay=60):
    """사용자가 넣은 순간 · 학습 · 분석이 끝난 순간 → 1분 안 요청은 하나로 묶어 보기 사본 갱신(12/21 총괄 · 30분 회차를 기다리지 않게)
    rebuild=True 면 먼저 화면 자료(report.json)를 다시 만듦(대기 줄처럼 아직 다시 만들지 않은 변화)"""
    def fire():
        with SNAP_LOCK:
            rb = SNAP["rebuild"]
            SNAP.update(t=None, rebuild=False)
        if rb:
            try:
                c = conn()
                try:
                    with LOCK:
                        collect.rebuild(c)
                finally:
                    c.close()
            except Exception as e:  # noqa: BLE001  못 해도 사본은 지난 자료로
                print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 사본 앞 화면 자료 다시 만들기 실패({type(e).__name__})", flush=True)
        _snap_now()
    with SNAP_LOCK:
        SNAP["rebuild"] = SNAP["rebuild"] or bool(rebuild)
        if SNAP["t"] is not None:
            return
        t = threading.Timer(delay, fire)
        t.daemon = True
        SNAP["t"] = t
        t.start()


def _ref_kick():
    """레퍼런스 분석을 뒤에서 한 번(scene_ai.py --refs · 하루 상한 안 · 겹치지 않게) → 끝나면 화면 자료 다시 만듦"""
    if not REF_BUSY.acquire(blocking=False):
        return  # 이미 도는 중 · 기다리는 것은 그 회차가 같이 처리

    def work():
        try:
            subprocess.run([sys.executable, "-B", str(HERE / "scene_ai.py"), "--refs"], cwd=str(HERE),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800)
            c = conn()
            try:
                with LOCK:
                    collect.rebuild(c)
            finally:
                c.close()
            _snap_soon()  # 12/21: 분석이 'done' 이 된 순간 보기 사본도
        except Exception as e:  # noqa: BLE001
            print(f"레퍼런스 분석 실패({type(e).__name__})", flush=True)
        finally:
            REF_BUSY.release()
    threading.Thread(target=work, daemon=True).start()


def _watch_market():
    """비서가 읽은 파일(IG 개인 · 빌리 · 도우인)이 생기거나 바뀌면 바로 받아 화면 자료 · 보기 사본 다시 만들기(12/8 · 총괄 · 기다리는 틈 없애기).
    받은 기록(ig_personal_files · cn_files)과 mtime 이 다른 파일만 · 같은 판(이름 · mtime)은 한 번만 시도 · 호출 0"""
    tried = {}
    while True:
        time.sleep(WATCH_EVERY)
        if len(tried) > 500:
            tried.clear()
        try:
            files = [f for f in MARKET_DIR.glob("*.json") if WATCH_RE.fullmatch(f.name) and f.is_file()]
            c = conn()
            try:
                seen = {}
                for q in ("SELECT name, mtime FROM ig_personal_files", "SELECT name, mtime FROM cn_files", "SELECT name, mtime FROM my_lists_files"):
                    try:
                        seen.update(dict(c.execute(q).fetchall()))
                    except sqlite3.Error:
                        pass
                todo = [(f.name, f.stat().st_mtime) for f in files]
                todo = [t for t in todo if seen.get(t[0]) != t[1] and tried.get(t, 0) < 3]
                try:  # 다른 세션의 추천 후보 파일(market_ext/candidates · 넘겨주기 H16 · 12/8) — 우리 tracker_* 는 빼서 다시 만들기가 돌지 않게
                    import suggest
                    sf = dict(c.execute("SELECT name, mtime FROM suggest_files").fetchall()) if c.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='suggest_files'").fetchone() else {}
                    cand = [(f.name, f.stat().st_mtime) for f in suggest.other_files()]
                    cand = [t for t in cand if sf.get(t[0]) != t[1] and tried.get(t, 0) < 3]
                except Exception:
                    cand = []
                todo += cand
                if not todo:
                    continue
                if cand:
                    try:  # 이름만 아는 YouTube 후보 → 채널 id(잠금 밖 · 하루 몇 단위)
                        suggest.resolve(c)
                    except Exception:
                        pass
                for t in todo:
                    tried[t] = tried.get(t, 0) + 1  # 같은 판은 3번까지만 다시 해 봄
                try:  # 표지 그림 받기는 LOCK 밖에서(화면 요청이 오래 기다리지 않게) → 아래 rebuild 안의 ingest 는 할 일 없음
                    import ig_personal
                    ig_personal.ingest(c)
                except Exception:
                    pass
                with LOCK:
                    collect.rebuild(c)  # 안에서 ig_personal.ingest · china.ingest(새 파일만)
                for t in todo:
                    tried[t] = 9  # 성공 · 다시 안 함
            finally:
                c.close()
            _snap_now()  # 12/21: 도는 중이면 버려지지 않게 '한 번 더' 표시
            print(f"{datetime.now():%H:%M} 비서 · 후보 파일 {len(todo)}개 받음 → 화면 자료 · 보기 사본 다시 만듦", flush=True)
        except Exception as e:
            print(f"비서 파일 받기 실패({type(e).__name__})", flush=True)


if __name__ == "__main__":
    try:  # 학습 도중 다시 켜졌으면 '학습 중'으로 남은 기록을 '중단됨'으로(지우지 않음)
        _c = conn()
        try:
            learnlog.mark_stale(_c)
        finally:
            _c.close()
    except Exception:
        pass
    threading.Thread(target=_watch_market, daemon=True).start()
    if PASSWORD:  # 12/20 접수함(맥에 못 보낸 주소 가져오기)
        threading.Thread(target=_inbox_loop, daemon=True).start()
    class Srv(ThreadingHTTPServer):
        def handle_error(self, request, client_address):  # 12/20: 오류 묶음 위에 날짜 · 시각 한 줄(옛 오류와 새 오류 구분)
            print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 요청 처리 중 오류", file=sys.stderr, flush=True)
            super().handle_error(request, client_address)

    srv = Srv(("127.0.0.1", PORT), partial(H, directory=str(HERE / "web")))
    print(f"계정 추적 화면: http://localhost:{PORT}  · 밖에서: https://{FUNNEL_HOST}:8443/ (Tailscale Funnel)", flush=True)
    print(f"비밀번호 출처: {PASSWORD_SOURCE}" if PASSWORD else "경고: 비밀번호가 없어 잠금 화면만 열려요.", flush=True)
    print("끄려면 Ctrl+C", flush=True)
    srv.serve_forever()
