#!/usr/bin/env python3
"""유튜브 다운로더 (이 컴퓨터 전용). 표준 라이브러리 서버 + yt-dlp 호출."""
import hashlib, hmac, ipaddress, json, os, re, secrets, shutil, signal, socket, subprocess, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote, quote, urljoin
import urllib.request, urllib.error

# 공용 유튜브 문지기(트렌드 분석/ops_check/yt_gate.py): 한 줄 · 간격 · 예산 · 걸리면 쉬기. 유튜브 요청은 모두 여기를 거쳐요.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ops_check"))
import yt_gate  # noqa: E402

PORT = 8780
BASE = os.path.dirname(os.path.abspath(__file__))
DL_DIR = os.path.join(BASE, "downloads")
os.makedirs(DL_DIR, exist_ok=True)
YTDLP = os.environ.get("YTDLP_PATH") or shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
TT_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
TT_SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}  # 짧은 링크: 받기 전에 최종 주소를 따라가 다시 검사
BILI_HOSTS = {"bilibili.com", "www.bilibili.com", "m.bilibili.com"}
BILI_SHORT_HOSTS = {"b23.tv"}  # 짧은 링크: 허용 도메인 안에서만 따라가 최종 주소를 다시 검사
X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
FB_HOSTS = {"facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com"}
FB_SHORT_HOSTS = {"fb.watch"}  # 짧은 링크: 허용 도메인 안에서만 따라가 최종 주소를 다시 검사
IG_HOSTS = {"instagram.com", "www.instagram.com"}
ALLOWED_HOSTS = YT_HOSTS | TT_HOSTS | TT_SHORT_HOSTS | IG_HOSTS | BILI_HOSTS | BILI_SHORT_HOSTS | X_HOSTS | FB_HOSTS | FB_SHORT_HOSTS
SHORT_HOSTS = TT_SHORT_HOSTS | BILI_SHORT_HOSTS | FB_SHORT_HOSTS  # 받기 전에 최종 주소로 바꿔 다시 검사
FINAL_HOSTS = TT_HOSTS | BILI_HOSTS | X_HOSTS | FB_HOSTS  # 짧은 링크를 펼친 최종 주소가 와야 하는 곳
# yt-dlp 가 이 추출기 계열만 쓰게 함(generic 끔 → 허용 목록 밖 사이트를 임의로 가져가지 않음)
ALLOWED_EXTRACTORS = "youtube,tiktok,instagram,BiliBili,twitter,facebook"
# 빌리빌리는 영상 파일 요청이 빌리빌리 쪽에서 계속 거절돼요(403 · 567). True 면 받기 요청을 바로 안내하고 끝내요. 되돌릴 때는 False.
BILI_BLOCKED = False
BILI_BLOCKED_MSG = "빌리빌리 쪽에서 영상 받기를 거절해서 지금은 받을 수 없어요. 나중에 다시 시도해 주세요."
QUALITIES = {"best": None, "1080": 1080, "720": 720, "480": 480, "mp3": "mp3"}
JOBS = {}
# 비밀번호(환경변수)가 있으면 같은 와이파이의 다른 기기도 접속 가능, 없으면 이 컴퓨터 전용
def shared_password():
    """공통 비밀번호: 맥 키체인(계정 keyword-rank · 서비스 trend-keyword-rank)에서 시작할 때 한 번 읽어 메모리에만 둬요.
    못 읽으면 YTDL_PASSWORD 환경변수로 대신하고 경고만 띄워요. 값은 어디에도 출력하지 않아요."""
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
        print("경고: 키체인에서 공통 비밀번호를 읽지 못했어요. YTDL_PASSWORD 방식으로 대신합니다.", flush=True)
    except Exception:
        print("경고: 키체인 확인 중 문제가 났어요. YTDL_PASSWORD 방식으로 대신합니다.", flush=True)
    return os.environ.get("YTDL_PASSWORD", ""), "환경변수"


PASSWORD, PASSWORD_SOURCE = shared_password()
SESSION_KEY_FILE = os.path.join(BASE, ".session_key")  # 로그인 쿠키 만드는 비밀 키(0600 · 숨김 · 값은 출력하지 않음)


def _session_key():
    """재시작해도 로그인이 유지되도록 키를 파일에 둬요. 파일이 없으면 한 번 만들어 0600 으로 저장."""
    try:
        with open(SESSION_KEY_FILE, "rb") as f:
            k = f.read()
        if len(k) >= 32:
            return k
    except FileNotFoundError:
        pass
    except OSError:
        return secrets.token_bytes(32)  # 파일을 못 읽으면 이번 실행에만 쓰는 키
    k = secrets.token_bytes(32)
    try:
        fd = os.open(SESSION_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(k)
    except OSError:
        pass
    return k


def make_token(pw):
    """로그인 쿠키 값 = 비밀 키로 만든 HMAC(비밀번호). 키 없이는 쿠키로 비밀번호를 맞혀 볼 수 없어요.
    비밀번호를 바꾸면 값이 달라져서 예전 로그인은 자동으로 무효가 돼요."""
    return hmac.new(_session_key(), pw.encode(), "sha256").hexdigest()


TOKEN = make_token(PASSWORD) if PASSWORD else secrets.token_hex(24)
FAILS = {}  # ip -> (틀린 횟수, 첫 실패 시각, 잠금 해제 시각) · 비밀번호 값은 저장하지 않음
FAILS_MAX = 2000  # 표가 무한히 커지지 않게 상한


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def host_allowed(h):
    # 서버는 이 컴퓨터(127.0.0.1)에만 열려 있고, 밖에서는 Tailscale Funnel(ts.net 주소)을 거쳐 들어와요.
    if h in ("localhost", "127.0.0.1"):
        return True
    return bool(PASSWORD) and h.endswith(".ts.net")


ACTIVE = {"n": 0}  # 받기(대기 포함) 수
ACTIVE_LOCK = threading.Lock()
ACTIVE_MAX = 10  # 연속으로 눌러 쌓을 수 있는 받기 상한(차례대로 한 번에 하나씩 보냄)
# 1x1 투명 GIF (alive.gif 응답용)
ALIVE_GIF = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00"
             b",\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


TT_VIDEO = re.compile(r"^/@[A-Za-z0-9._-]{1,64}/video/[0-9]{5,25}/?$")
TT_SHORT = re.compile(r"^/[A-Za-z0-9]{4,20}/?$")
IG_POST = re.compile(r"^/(reel|reels|p)/[A-Za-z0-9_-]{5,20}/?$")
BILI_VIDEO = re.compile(r"^/video/(BV[0-9A-Za-z]{10}|av[0-9]{1,15})/?$")
BILI_SHORT = re.compile(r"^/[A-Za-z0-9]{5,20}/?$")
X_POST = re.compile(r"^/[A-Za-z0-9_]{1,15}/status/[0-9]{5,25}/?$")
FB_PATH = re.compile(r"^/(?:[A-Za-z0-9.\-]{1,80}/(?:videos|posts|reel)/[A-Za-z0-9._-]{1,50}|reel/[0-9]{5,25}|share/[rv]/[A-Za-z0-9_-]{5,30})/?$")
FB_SHORT = re.compile(r"^/[A-Za-z0-9_-]{5,20}/?$")


def valid_url(u):
    """받을 수 있는 주소만 True. 유튜브: watch?v= · youtu.be/ · shorts/ / 틱톡: @사용자/video/번호 / 인스타: reel · p"""
    try:
        p = urlparse(u.strip())
    except Exception:
        return False
    if p.scheme not in ("http", "https"):
        return False
    host = (p.hostname or "").lower()
    path = p.path or ""
    if host in TT_SHORT_HOSTS:
        return bool(TT_SHORT.match(path))  # 짧은 링크는 normalize_url 에서 최종 주소로 바꾼 뒤 다시 검사
    if host in BILI_SHORT_HOSTS:
        return bool(BILI_SHORT.match(path))
    if host in X_HOSTS:
        return bool(X_POST.match(path))
    if host in FB_SHORT_HOSTS:
        return bool(FB_SHORT.match(path))
    if host in FB_HOSTS:
        if path in ("/watch", "/watch/"):
            vs = parse_qs(p.query).get("v", [])
            return len(vs) == 1 and bool(re.fullmatch(r"[0-9]{5,25}", vs[0]))
        return bool(FB_PATH.match(path))
    if host in BILI_HOSTS:
        return bool(BILI_VIDEO.match(path))
    if host in TT_HOSTS:
        return bool(TT_VIDEO.match(path))
    if host in IG_HOSTS:
        return bool(IG_POST.match(path))
    if host not in YT_HOSTS:
        return False
    if host == "youtu.be":
        return bool(VIDEO_ID.match(path.lstrip("/")))
    if path == "/watch":
        vs = parse_qs(p.query).get("v", [])
        return len(vs) == 1 and bool(VIDEO_ID.match(vs[0]))
    if path.startswith("/shorts/"):
        return bool(VIDEO_ID.match(path[len("/shorts/"):].rstrip("/")))
    return False


def canon_youtube(u):
    """유튜브 주소를 영상 하나짜리 주소로 줄여요. list · index · t 같은 덧붙은 값은 버려요.
    yt-dlp 의 youtube 추출기는 &list= 가 붙은 watch 주소를 맡지 않아서 미리 줄여요(허용 추출기는 그대로)."""
    p = urlparse(u)
    host = (p.hostname or "").lower()
    if host not in YT_HOSTS:
        return u
    path = p.path or ""
    qs = parse_qs(p.query)
    if host == "youtu.be":
        vid = path.lstrip("/").split("/")[0]
    elif path == "/watch":
        vid = (qs.get("v", [""]) or [""])[0]
    elif path.startswith("/shorts/"):
        vid = path[len("/shorts/"):].split("/")[0]
    else:
        vid = ""
    if VIDEO_ID.match(vid):
        return f"https://www.youtube.com/watch?v={vid}"
    if "list" in qs or path.startswith("/playlist"):
        raise ValueError("재생목록 주소예요. 영상 하나의 주소를 넣어 주세요.")
    return u


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 직접 따라가며 주소마다 허용 도메인인지 검사


def normalize_url(u):
    """틱톡 짧은 링크(vm/vt)는 허용 도메인 안에서만 따라가 최종 영상 주소로 바꿔요. 그 밖의 주소는 그대로."""
    p = urlparse(u)
    if (p.hostname or "").lower() not in SHORT_HOSTS:
        return u
    opener = urllib.request.build_opener(_NoRedirect)
    cur = u
    for _ in range(4):
        cp = urlparse(cur)
        if cp.scheme != "https" or (cp.hostname or "").lower() not in (SHORT_HOSTS | FINAL_HOSTS):
            raise ValueError("짧은 링크가 허용되지 않은 곳으로 넘어가서 막았어요.")
        req = urllib.request.Request(cur, headers={"User-Agent": "Mozilla/5.0"}, method="GET")
        try:
            with opener.open(req, timeout=15) as r:
                break  # 200 이면 여기가 최종 주소
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                cur = urljoin(cur, e.headers.get("Location"))
                continue
            raise ValueError("틱톡 짧은 링크를 열 수 없어요. 영상 주소를 직접 붙여 넣어 주세요.")
    else:
        raise ValueError("틱톡 짧은 링크의 넘겨가기가 너무 많아요.")
    if not valid_url(cur) or (urlparse(cur).hostname or "").lower() not in FINAL_HOSTS:
        raise ValueError("이 틱톡 주소는 영상 주소가 아니에요. 영상 주소를 붙여 넣어 주세요.")
    return cur


REASON_LABEL = {"login": "로그인 필요", "removed": "삭제됨 · 비공개", "region": "지역 제한",
                "old_tool": "도구 오래됨", "other": "그 밖의 이유"}


def explain_failure(text):
    """yt-dlp 오류 글을 (분류, 쉬운 한국어 안내)로 바꿔요. 원문은 밖으로 내보내지 않아요."""
    t = (text or "").lower()
    if ("facebook" in t or "x.com" in t or "twitter" in t) and ("login" in t or "log in" in t or "cookies" in t or "authentication" in t):
        return "login", "이 사이트가 로그인을 요구해서 지금은 받을 수 없어요. 공개 영상 주소만 가능해요."
    if ("facebook" in t or "twitter" in t) and ("not available" in t or "unavailable" in t or "no video" in t):
        return "removed", "이 글에서 영상을 찾을 수 없거나 비공개·삭제된 글이에요."
    if "instagram" in t and ("login" in t or "log in" in t or "cookies" in t or "authentication" in t or "not available" in t):
        return "login", "인스타그램이 로그인을 요구해서 지금은 받을 수 없어요. 공개 릴스 주소만 가능해요."
    if "instagram" in t and "no video" in t:
        return "removed", "이 인스타그램 게시물에는 영상이 없어요. 영상이 있는 릴스 주소를 넣어 주세요."
    if "bilibili" in t and ("login" in t or "vip" in t or "大会员" in t or "membership" in t):
        return "login", "빌리빌리에서 로그인이나 유료 회원이 필요한 영상이라 받을 수 없어요."
    if "bilibili" in t and ("not found" in t or "deleted" in t or "unavailable" in t):
        return "removed", "빌리빌리에서 이 영상을 찾을 수 없어요. 지워졌거나 비공개일 수 있어요."
    if "tiktok" in t and ("not available" in t or "private" in t or "unavailable" in t):
        return "removed", "틱톡에서 이 영상을 받을 수 없어요. 비공개거나 지워졌을 수 있어요."
    if "private video" in t:
        return "removed", "비공개 영상이라 받을 수 없어요."
    if "confirm your age" in t or "age-restricted" in t or "age restricted" in t:
        return "login", "연령 제한 영상이라 로그인 없이는 받을 수 없어요."
    if "available in your country" in t or "geo" in t or "blocked it in your country" in t:
        return "region", "지역 제한으로 이 나라에서는 받을 수 없는 영상이에요."
    if "video unavailable" in t or "has been removed" in t or "terminated" in t:
        return "removed", "삭제됐거나 볼 수 없는 영상이에요."
    if "no suitable extractor" in t:
        return "other", "이 주소 형식은 받을 수 없어요. 유튜브 영상 주소(watch?v=…)를 넣어 주세요."
    if "unsupported url" in t or "is not a valid url" in t or "incomplete youtube id" in t or "no video" in t:
        return "other", "올바른 유튜브 영상 주소가 아니에요. 주소를 다시 확인해 주세요."
    if "sign in to confirm" in t or "not a bot" in t:
        return "other", BOT_MSG
    if "ffmpeg" in t and ("not found" in t or "not installed" in t):
        return "other", "ffmpeg가 없어요. 터미널에서 brew install ffmpeg 를 실행해 주세요."
    if "unable to download" in t or "http error 403" in t or "signature" in t or "nsig" in t or "unable to extract" in t or "http error 4" in t:
        return "old_tool", ("다운로드에 실패했어요. yt-dlp가 오래돼서일 수 있어요. "
                "yt-dlp 는 매일 밤 자동으로 새 버전으로 갱신돼요. 내일 다시 시도해 주세요.")
    if "urlopen error" in t or "network" in t or "timed out" in t:
        return "other", "인터넷 연결을 확인해 주세요."
    return "other", "알 수 없는 오류가 났어요. yt-dlp 는 매일 밤 자동으로 갱신돼요. 잠시 뒤 다시 시도해 주세요."


def friendly_error(text):
    return explain_failure(text)[1]


BOT_MSG = "유튜브가 이 맥의 접속을 잠시 자동 접속으로 의심하고 있어요. 영상 문제가 아니에요. 몇 분~몇 시간 뒤에 한 번만 다시 해 주세요(계속 누르면 더 오래 막힐 수 있어요)."
class ToolError(RuntimeError):
    """이미 쉬운 말로 바꾼 오류. 한 번 더 바꾸지 않게 따로 표시해요(12/21 '알 수 없는 오류' 원인: 두 번 바꿔서 기본 문구로 빠졌음)."""


def log_fail(where, text, cat):
    """실패 원인을 server.err.log 에 한 줄로 남겨요. 주소 · 값은 가리고 첫 오류 줄만."""
    try:
        lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
        first = next((l for l in lines if "error" in l.lower()), lines[0] if lines else "")
        first = re.sub(r"https?://\S+", "<주소>", first)
        first = re.sub(r"(?i)(cookie|token|password|key)\S*\s*[=:]\s*\S+", r"\1=<값>", first)
        print(f"[{time.strftime('%m-%d %H:%M:%S')}] {where} 실패 · 분류={cat} · 원문={first[:160]}", file=sys.stderr, flush=True)
    except Exception:
        pass  # 기록 실패가 받기 · 조회를 막지 않게


JOB_PUBLIC = ("state", "percent", "stage", "speed", "eta", "title", "quality", "custom", "name", "notice", "reason", "error")


def job_public(j):
    """작업 정보 중 화면에 보여도 되는 칸만(파일 경로 같은 내부 값은 뺌)."""
    return {k: j[k] for k in JOB_PUBLIC if k in j}


def fail_job(job, text):
    cat, msg = explain_failure(text)
    log_fail("받기", text, cat)
    job.update(state="error", error=msg, reason=REASON_LABEL[cat])


# yt-dlp 새 버전 확인(하루 1번 · 알림만 · 자동 업데이트는 안 함)
YTDLP_INFO = {"installed": "", "latest": "", "outdated": False, "checked": ""}


def _ver_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def check_ytdlp_once():
    inst = ""
    try:
        r = subprocess.run([YTDLP, "--version"], capture_output=True, text=True, timeout=20)
        inst = r.stdout.strip()
    except Exception:
        pass
    latest = ""
    try:
        req = urllib.request.Request("https://pypi.org/pypi/yt-dlp/json", headers={"User-Agent": "ytdl-server"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            latest = json.loads(resp.read(2_000_000)).get("info", {}).get("version", "")
    except Exception:
        pass
    outdated = False
    try:
        outdated = bool(inst and latest) and _ver_key(latest) > _ver_key(inst)
    except ValueError:
        pass
    YTDLP_INFO.update(installed=inst, latest=latest, outdated=outdated, checked=time.strftime("%Y-%m-%d"))


def ytdlp_checker():
    while True:
        check_ytdlp_once()
        time.sleep(86400)


# 유튜브 요청 차례표: 서버 안에서 앞에서부터 한 번에 하나씩 문지기로 보내요(조회 · 받기 · 댓글 모두 같은 줄).
YT_LINE = threading.Condition()
YT_QUEUE = []
_YT_SEQ = [0]
YT_WAIT_MAX = 1800  # 차례 기다림 상한(초)


class JobCancelled(Exception):
    """사용자가 받기를 취소했어요(내부용 · 화면에는 따로 안 보여요)."""


def yt_run(cmd, url, who, kind, job=None, **kw):
    """유튜브 요청은 차례표로 한 줄 세운 뒤 문지기(yt_gate.run)로 보내요. 유튜브가 아니면 바로 실행."""
    if not yt_gate.is_youtube(url):
        return yt_gate.run(cmd, url=url, who=who, kind=kind, **kw)
    with YT_LINE:
        _YT_SEQ[0] += 1
        ticket = _YT_SEQ[0]
        YT_QUEUE.append(ticket)
    try:
        deadline = time.time() + YT_WAIT_MAX
        with YT_LINE:
            while YT_QUEUE[0] != ticket:
                if job is not None and job.get("cancel"):
                    raise JobCancelled()
                if job is not None:
                    job["stage"] = "대기 중 (%d번째)" % (YT_QUEUE.index(ticket) + 1)
                if time.time() > deadline:
                    raise yt_gate.Busy("유튜브 요청이 많이 밀려 있어요. 잠시 뒤에 다시 해 주세요.")
                YT_LINE.wait(1.0)
        if job is not None:
            job["stage"] = ""  # 차례가 왔어요(진행률 표시로 돌아감)
        return yt_gate.run(cmd, url=url, who=who, kind=kind, **kw)
    finally:
        with YT_LINE:
            if ticket in YT_QUEUE:
                YT_QUEUE.remove(ticket)
            YT_LINE.notify_all()


INFO_DIR = os.path.join(BASE, ".info_cache")  # 조회 결과 임시 저장(15분 · 숨김 · 받은 파일 목록에 안 보임 · 0600)
INFO_TTL = 15 * 60


def _info_file(url):
    return os.path.join(INFO_DIR, hashlib.sha1(url.encode("utf-8")).hexdigest() + ".json")


def info_cache_fresh(url):
    p = _info_file(url)
    try:
        if time.time() - os.path.getmtime(p) < INFO_TTL:
            return p
    except OSError:
        pass
    return None


def info_cache_put(url, text):
    try:
        os.makedirs(INFO_DIR, mode=0o700, exist_ok=True)
        now = time.time()
        for n in os.listdir(INFO_DIR):  # 15분 지난 것은 조용히 지움
            fp = os.path.join(INFO_DIR, n)
            try:
                if now - os.path.getmtime(fp) >= INFO_TTL:
                    os.remove(fp)
            except OSError:
                pass
        p = _info_file(url)
        tmp = p + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, p)
    except OSError:
        pass  # 저장을 못 해도 받기는 그대로 돼요(다시 조회)


def info_summary(d):
    return {
        "title": d.get("title"), "thumbnail": d.get("thumbnail"),
        "duration": d.get("duration"), "channel": d.get("channel") or d.get("uploader"),
        "id": d.get("id"),
    }


def run_info(url):
    cp = info_cache_fresh(url)
    if cp:  # 15분 안에 같은 주소를 조회했으면 유튜브를 다시 부르지 않아요
        with open(cp, encoding="utf-8") as f:
            return info_summary(json.load(f))
    cmd = [YTDLP, "--use-extractors", ALLOWED_EXTRACTORS, "--no-playlist", "--no-warnings", "--skip-download", "-J", "--", url]
    r = yt_run(cmd, url=url, who="다운로더", kind="info", timeout=60, capture_output=True, text=True)
    if getattr(r, "gate_blocked", False):
        raise yt_gate.Cooldown(yt_gate.status()["cooldown_until"])
    if r.returncode != 0:
        cat, msg = explain_failure(r.stderr)
        log_fail("조회", r.stderr, cat)
        raise ToolError(msg)
    info_cache_put(url, r.stdout)
    return info_summary(json.loads(r.stdout))


def build_args(url, quality, info_json=None, tmpdir=None):
    out = os.path.join(DL_DIR, "%(title).80s [%(id)s].%(ext)s")
    a = [YTDLP, "--use-extractors", ALLOWED_EXTRACTORS, "--no-playlist", "--newline", "--no-warnings", "--no-mtime",
         "--max-filesize", "2G", "--match-filter", "!is_live",
         "--progress-template", "download:PROG|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
         "--print", "after_move:FILE|%(filepath)s", "-o", out]
    if tmpdir:  # 만드는 중 임시 파일(.part 등)은 이 작업 전용 폴더에만 둬요 → 취소하면 이 폴더째 지움
        a += ["-P", "temp:" + tmpdir]
    if (urlparse(url).hostname or "").lower() in BILI_HOSTS:
        a += ["--http-chunk-size", "10M"]  # 빌리빌리 영상 조각 크기를 키워야 403/567 이 줄어요(시험 확인 2026-12-08)
    if quality == "mp3":
        a += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
    else:
        h = QUALITIES[quality]
        f = f"[height<={h}]" if h else ""
        a += ["-f", f"bv*{f}[vcodec^=avc1]+ba[ext=m4a]/bv*{f}[ext=mp4]+ba[ext=m4a]/bv*{f}+ba/b{f}/b", "--merge-output-format", "mp4"]
    if info_json:  # 조회 때 받은 정보를 그대로 씀(유튜브를 다시 부르지 않음 · yt-dlp 는 이때 주소를 다시 보지 않음)
        a += ["--load-info-json", info_json]
    return a + ["--", url]


# 받기 결과 기록(한 줄씩 · 시각 · 플랫폼 · 성공/실패 · 짧은 분류만). 주소 · 제목 · IP · 오류 원문은 적지 않아요.
JOBS_LOG = os.path.join(BASE, "jobs.jsonl")
JOBS_LOG_MAX = 500  # 줄 수 상한(넘으면 오래된 줄부터 버림)
_JOBS_LOCK = threading.Lock()


def plat_of(url):
    h = (urlparse(url).hostname or "").lower()
    for name, hosts in (("youtube", YT_HOSTS), ("tiktok", TT_HOSTS | TT_SHORT_HOSTS), ("instagram", IG_HOSTS),
                        ("bilibili", BILI_HOSTS | BILI_SHORT_HOSTS), ("x", X_HOSTS), ("facebook", FB_HOSTS | FB_SHORT_HOSTS)):
        if h in hosts:
            return name
    return "other"


def log_job(url, ok, why):
    try:
        row = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "plat": plat_of(url),
                          "ok": bool(ok), "why": str(why)[:40]}, ensure_ascii=False)
        with _JOBS_LOCK:
            lines = []
            if os.path.isfile(JOBS_LOG):
                with open(JOBS_LOG, encoding="utf-8") as f:
                    lines = f.read().splitlines()
            lines.append(row)
            lines = lines[-JOBS_LOG_MAX:]
            tmp = JOBS_LOG + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            os.replace(tmp, JOBS_LOG)
    except Exception:
        pass  # 기록 실패가 받기를 막지 않게


def _handle_line(job, line, lines):
    line = line.strip()
    if line.startswith("PROG|"):
        _, pct, sp, eta = (line.split("|") + ["", "", ""])[:4]
        try:
            job["percent"] = float(pct.strip().rstrip("%"))
        except ValueError:
            pass
        job["speed"], job["eta"] = sp.strip(), eta.strip()
    elif line.startswith("FILE|"):
        job["file"] = line[5:]
    elif line:
        lines.append(line)
        if "[Merger]" in line or "[ExtractAudio]" in line:
            job["stage"] = "변환·합치는 중…"


def _tail_log(path, job, lines, stop):
    """문지기가 yt-dlp 를 도는 동안 진행 기록 파일을 따라 읽어 진행률을 화면에 보내요."""
    pos, carry = 0, ""
    while True:
        done = stop.is_set()
        data = b""
        try:
            with open(path, "rb") as f:
                f.seek(pos)
                data = f.read()
                pos += len(data)
        except OSError:
            pass
        if data:
            parts = (carry + data.decode("utf-8", "replace")).split("\n")
            carry = parts.pop()
            for ln in parts:
                _handle_line(job, ln, lines)
        if done:
            if carry:
                _handle_line(job, carry, lines)
            return
        time.sleep(0.4)


def _job_pids(log_path):
    """이 받기 로그 파일을 열고 있는 프로세스 번호(우리가 만든 yt-dlp · 그 자식). 맥 기본 도구 lsof 사용."""
    try:
        r = subprocess.run(["/usr/sbin/lsof", "-t", log_path], capture_output=True, text=True, timeout=10)
        return [int(x) for x in r.stdout.split() if x.isdigit()]
    except Exception:
        return []


def _stop_job_procs(log_path):
    """취소: 이 작업이 시작한 yt-dlp 묶음(새 프로세스 묶음 맨 앞 번호 = 자기 번호)만 멈춰요.
    자식(ffmpeg 등)은 같은 묶음이라 함께 멈춰요. 다른 프로세스는 건드리지 않아요."""
    me = os.getpid()
    for pid in _job_pids(log_path):
        if pid == me:
            continue
        try:
            if os.getpgid(pid) == pid:  # 우리가 start_new_session 으로 따로 만든 묶음의 맨 앞만
                os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass  # 이미 끝났으면 그냥 넘어가요


def _cancel_watch(job, log_path, stop):
    """취소 표시가 서면 이 작업의 yt-dlp 를 멈춰요. 문지기 대기 중에 시작해도 시작하는 순간 멈춰요."""
    while not stop.is_set():
        if job.get("cancel"):
            _stop_job_procs(log_path)
        stop.wait(0.5)


def download_once(job, url, quality, info_json, log_path, tmpdir):
    if job.get("cancel"):
        raise JobCancelled()
    args = build_args(url, quality, info_json, tmpdir)
    lines = []
    with open(log_path, "wb") as out:
        stop = threading.Event()
        t = threading.Thread(target=_tail_log, args=(log_path, job, lines, stop), daemon=True)
        t.start()
        w = threading.Thread(target=_cancel_watch, args=(job, log_path, stop), daemon=True)
        w.start()
        try:
            r = yt_run(args, url=url, who="다운로더", kind="download", job=job, timeout=3 * 3600,
                       capture_output=False, stdout=out, stderr=subprocess.PIPE, text=True,
                       start_new_session=True)  # 취소 때 이 작업만 멈추려고 따로 묶음(새 프로세스 그룹)으로 실행
        finally:
            stop.set()
            t.join(15)
            w.join(15)
    if getattr(r, "gate_blocked", False):
        raise yt_gate.Cooldown(yt_gate.status()["cooldown_until"])
    return r, lines


FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
CONVERT_MAX_SEC = 3 * 3600  # 변환 상한(넘으면 멈추고 받은 그대로 둠)


def _probe_codec(path, stream):
    """첫 번째 영상(v) 또는 소리(a) 줄의 코드 이름. 못 읽으면 빈 문자열."""
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", stream + ":0",
                            "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=60)
        return r.stdout.strip().splitlines()[0].strip() if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:
        return ""


def _end_convert(p):
    """변환 프로세스 묶음을 멈춰요: 먼저 정상 종료 신호, 3초 안에 안 끝나면 강제 종료. 이 변환(p)만 대상."""
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass
    t0 = time.time()
    while p.poll() is None and time.time() - t0 < 3:
        time.sleep(0.2)
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    p.wait()


CONVERT_SEM = threading.BoundedSemaphore(2)  # 변환은 동시에 2개까지(여러 개를 받아도 줄 서서 느려지지 않게 · 총괄 지시 12/22)
# 1순위: 맥 하드웨어 인코더, 품질 기준(-q:v 60). 측정(1분 1080×1920): 6.5초 · 40MB(원본 2.3배) · SSIM 0.987
VT_ARGS = ["-c:v", "h264_videotoolbox", "-allow_sw", "0", "-q:v", "60"]
# 2순위(하드웨어가 안 될 때): libx264 veryfast · crf 23. 측정: 8.9초 · 38MB · SSIM 0.987
SW_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]


def _probe_duration(path):
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip().splitlines()[0])
    except Exception:
        return 0.0


def _read_progress(stream, job, dur, t0):
    """ffmpeg 의 -progress 줄을 읽어 진행 % 와 남은 시간을 화면 줄에 적어요."""
    for line in stream:
        line = line.strip()
        if not line.startswith("out_time_us="):
            continue
        try:
            sec = int(line.split("=", 1)[1]) / 1e6
        except ValueError:
            continue
        if dur <= 0 or sec <= 0:
            continue
        pct = min(99.0, sec / dur * 100)
        el = time.time() - t0
        rate = sec / el if el > 0 else 0
        left = (dur - sec) / rate if rate > 0 else 0
        job["percent"] = round(pct, 1)
        job["stage"] = "변환 중 · %d%%%s" % (pct, (" · 남은 약 %d초" % max(1, round(left))) if left else "")


def _convert_once(job, enc_args, path, out, tmpdir, dur):
    """ffmpeg 한 번 돌리기. 취소되면 JobCancelled, 아니면 종료 코드 돌려줌."""
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", path,
            "-map", "0:v:0", "-map", "0:a:0?", "-threads", "0", "-pix_fmt", "yuv420p"] + enc_args + [
            "-movflags", "+faststart", "-progress", "pipe:1", out]
    t0 = time.time()
    with open(os.path.join(tmpdir, "ffmpeg.log"), "ab") as errf:
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errf,
                             text=True, start_new_session=True)  # 취소 때 이 변환만 멈추려고 따로 묶음으로 실행
        rd = threading.Thread(target=_read_progress, args=(p.stdout, job, dur, t0), daemon=True)
        rd.start()
        deadline = time.time() + CONVERT_MAX_SEC
        while True:
            try:
                p.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if job.get("cancel") or time.time() > deadline:
                    _end_convert(p)
                    break
        rd.join(5)
    if job.get("cancel"):
        raise JobCancelled()
    return p.returncode


def to_h264(job, path, tmpdir):
    """받은 mp4 의 영상이 h264 가 아니면(VP9 · AV1 · HEVC) h264 + aac 로 바꿔 같은 자리에 둬요.
    h264 면 그대로. 실패하면 받은 파일을 그대로 두고 알림만 남겨요. 취소하면 JobCancelled.
    반환: 알림 문구 또는 None."""
    if not path.lower().endswith(".mp4"):
        return None
    vc = _probe_codec(path, "v")
    if not vc or vc == "h264":
        return None
    ac = _probe_codec(path, "a")
    dur = _probe_duration(path)
    out = os.path.join(tmpdir, "h264.mp4")  # 변환 결과는 이 작업 폴더에 먼저 만들고, 다 되면 원래 자리로 옮겨요
    audio = ["-c:a", "copy"] if ac == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    job["stage"] = "변환 차례를 기다리는 중…"
    while not CONVERT_SEM.acquire(timeout=0.5):  # 동시 변환 2개가 차 있으면 기다림(취소하면 바로 나감)
        if job.get("cancel"):
            raise JobCancelled()
    try:
        job["percent"] = 0
        job["stage"] = "변환 중 · 0%"
        rc = _convert_once(job, VT_ARGS + audio, path, out, tmpdir, dur)
        if rc != 0:  # 하드웨어가 안 되면 소프트웨어로 한 번 더
            if os.path.exists(out):
                os.remove(out)
            rc = _convert_once(job, SW_ARGS + audio, path, out, tmpdir, dur)
    finally:
        CONVERT_SEM.release()
    job["stage"] = ""
    if rc != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
        return "영상 형식을 바꾸지 못해서 받은 그대로 저장했어요."
    os.replace(out, path)  # 같은 폴더 안에서 바꿔 끼움
    return None


def _trash_job_file(job):
    """취소한 받기의 파일(받은 원본 · 변환 중 취소한 원본)을 휴지통으로 옮겨 목록에서 빼요.
    영구 삭제가 아니라서 휴지통 되돌리기 · 7일 정리 규칙을 그대로 따라요(총괄 지시 12/22)."""
    fp = job.get("file")
    if not fp or not safe_path(fp) or not os.path.isfile(fp):
        return
    if os.path.dirname(os.path.realpath(fp)) != os.path.realpath(DL_DIR):  # downloads/ 바로 안의 파일만
        return
    name = os.path.basename(fp)
    with _RENAME_LOCK:
        os.makedirs(TRASH_DIR, mode=0o700, exist_ok=True)
        tname = _trash_name(name)
        dst = os.path.join(TRASH_DIR, tname)
        if not safe_path(dst):
            return
        try:
            os.rename(fp, dst)
        except OSError:
            return
        ti = _load_trash()
        ti[tname] = {"name": name, "orig": None, "t": int(time.time())}
        _save_trash(ti)


def worker(jid, url, quality):
    job = JOBS[jid]
    lp = os.path.join(INFO_DIR, jid + ".log")
    tmp = os.path.join(INFO_DIR, jid + ".tmp")  # 이 작업 전용 임시 폴더(취소 · 끝난 뒤 통째로 지움)
    try:
        os.makedirs(INFO_DIR, mode=0o700, exist_ok=True)
        os.makedirs(tmp, mode=0o700, exist_ok=True)
        info = info_cache_fresh(url)
        r, lines = download_once(job, url, quality, info, lp, tmp)
        if job.get("cancel"):
            return  # 취소됐으면 화면 줄은 이미 뺐어요. 실패 기록 · 다시 받기 없음
        if r.returncode != 0 and info:  # 저장된 조회 결과로 실패하면 한 번만 다시 조회
            job["stage"] = ""
            r, lines = download_once(job, url, quality, None, lp, tmp)
            if job.get("cancel"):
                return
        fp = job.get("file")
        if r.returncode == 0 and fp and safe_path(fp) and os.path.isfile(fp):
            note = to_h264(job, fp, tmp)  # 영상 형식이 h264 가 아니면 바꿔 저장(인스타 VP9 → 파인더 미리보기 안 되는 문제)
            if note:
                job["notice"] = note
            name = os.path.basename(fp)
            custom = job.get("custom")
            if custom:  # 사용자가 정한 이름으로 바꿈(이름 바꾸기와 같은 규칙). 못 바꾸면 원래 이름 그대로 두고 알림
                with _RENAME_LOCK:
                    _code, msg, newname = _apply_rename(name, custom)
                if msg:
                    job["notice"] = "받았어요. 정한 이름은 쓸 수 없어서 원래 이름으로 저장했어요. (" + msg + ")"
                else:
                    name = newname
                job["title"] = name  # 진행 줄 제목도 받은 파일 이름과 같게(바꾸기가 실패했으면 원래 이름)
            job.update(state="done", percent=100, name=name)
            log_job(url, True, "완료")
        else:
            fail_job(job, (r.stderr or "") + "\n" + "\n".join(lines))
            log_job(url, False, job.get("reason") or "그 밖의 이유")
    except JobCancelled:
        pass  # 사용자가 취소 · 화면 줄은 이미 뺐어요
    except yt_gate.Cooldown as e:
        job.update(state="error", error=str(e), reason="쉬는 중")
        log_job(url, False, "쉬는 중")
    except yt_gate.Busy as e:
        job.update(state="error", error=str(e), reason="대기 초과")
        log_job(url, False, "대기 초과")
    except Exception as e:
        if job.get("cancel"):
            return  # 취소 중에 난 오류는 알리지 않음
        fail_job(job, str(e))
        log_job(url, False, job.get("reason") or "그 밖의 이유")
    finally:
        try:
            os.remove(lp)
        except OSError:
            pass
        if job.get("cancel"):
            _trash_job_file(job)  # 취소한 항목은 받지 않은 것으로: 받아 둔 파일도 휴지통으로(되돌리기 가능)
        shutil.rmtree(tmp, ignore_errors=True)  # 만들다 만 임시 파일 정리(취소 · 실패 · 완료 모두). 이 작업 폴더만 지움
        with ACTIVE_LOCK:
            ACTIVE["n"] -= 1


def cancel_job(jid):
    """진행 중 받기 취소(2026-12-22 총괄 일감). 이 서버가 가진 작업 번호만 찾고, 목록에서 빼고 멈춤 표시를 세워요.
    실제 프로세스 정지 · 임시 파일 정리는 그 작업의 워커 · 감시 스레드가 해요. 완료된 것은 여기서 지우지 않아요(지우기 사용)."""
    job = JOBS.get(jid)
    if not job or job.get("state") != "running":
        return 404, "취소할 작업이 없어요. 이미 끝났거나 없는 작업이에요."
    job["cancel"] = True
    JOBS.pop(jid, None)
    return 200, None


def safe_path(path):
    """downloads/ 밖으로 나가는 경로는 거부."""
    real = os.path.realpath(path)
    root = os.path.realpath(DL_DIR)
    return real.startswith(root + os.sep)


# 받은 파일 이름 바꾸기(2026-12-21 총괄 일감 · 사용자 지시). 확장자는 서버가 원래 것으로 고정.
RENAME_FORBID = set('/\\:*?"<>|')
NAME_MAX_BYTES = 200  # 확장자 포함 파일 이름 바이트 상한(파일 시스템 한계 255 안쪽으로 여유)
_RENAME_LOCK = threading.Lock()


def rename_target(old, new_stem):
    """새 파일 이름(확장자 포함)을 계산. 안 되면 (None, 쉬운 말 안내)."""
    return check_stem(new_stem, os.path.splitext(old)[1])


def check_stem(new_stem, ext):
    """이름 규칙(이름 바꾸기 · 받기 시작 때 이름이 같이 씀). 돌려주는 값: (ext 를 붙인 이름 또는 None, 안내 또는 None)."""
    s = (new_stem or "").strip()
    if ext and s.lower().endswith(ext.lower()):  # 사용자가 확장자를 같이 넣었으면 한 번만 떼기
        s = s[: -len(ext)]
    s = s.strip().rstrip(". ")
    if not s:
        return None, "이름을 입력해 주세요."
    if s.startswith("."):
        return None, "이름은 점(.)으로 시작할 수 없어요."
    if ".." in s:
        return None, "이름에 점 두 개(..)는 쓸 수 없어요."
    if any(c in RENAME_FORBID or ord(c) < 32 for c in s):
        return None, '이름에 쓸 수 없는 글자가 있어요. / \\ : * ? " < > | 는 빼 주세요.'
    target = s + ext
    if len(target.encode("utf-8")) > NAME_MAX_BYTES:
        return None, "이름이 너무 길어요. 조금 짧게 해 주세요."
    return target, None


RENAME_MAP = os.path.join(DL_DIR, ".rename_orig.json")  # 원래 이름 기록(숨김 파일 · 목록 · 받기에서 제외)


def _load_map():
    try:
        with open(RENAME_MAP, encoding="utf-8") as f:
            m = json.load(f)
        return {k: v for k, v in m.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(m, dict) else {}
    except Exception:
        return {}


def _save_map(m):
    try:
        tmp = RENAME_MAP + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        os.replace(tmp, RENAME_MAP)
    except Exception:
        pass  # 기록 실패가 이름 바꾸기를 막지 않게


# 지우기 · 휴지통(2026-12-21 총괄 일감). 영구 삭제 대신 downloads/.휴지통/ 으로 옮겨 되돌릴 수 있게 해요.
TRASH_DIR = os.path.join(DL_DIR, ".휴지통")  # 숨김 폴더 · 받은 파일 목록에 안 보임
TRASH_INDEX = os.path.join(TRASH_DIR, ".index.json")  # 휴지통 파일 이름 → {원래 이름 · 원래 이름 기록 · 지운 시각}
TRASH_KEEP_SEC = 7 * 86400  # 7일 지나면 서버가 조용히 정리


def _valid_listed_name(name):
    """받은 파일 목록에 있는 이름인지 모양만 검사(경로 구분자 · 점 · 제어문자 · 빈 이름 거절)."""
    return bool(name) and name == os.path.basename(name) and "/" not in name and "\\" not in name \
        and not name.startswith(".") and "\x00" not in name and not any(ord(c) < 32 for c in name)


def _load_trash():
    try:
        with open(TRASH_INDEX, encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def _save_trash(m):
    try:
        os.makedirs(TRASH_DIR, mode=0o700, exist_ok=True)
        tmp = TRASH_INDEX + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        os.replace(tmp, TRASH_INDEX)
        return True
    except Exception:
        return False


def _trash_name(name):
    """휴지통 안에서 겹치지 않는 이름. 같은 이름이 있으면 지운 시각을 붙여요."""
    stem, ext = os.path.splitext(name)
    ti = _load_trash()
    cand, n = name, 1
    stamp = time.strftime("%y%m%d-%H%M%S")
    while os.path.lexists(os.path.join(TRASH_DIR, cand)) or cand in ti:
        cand = f"{stem} ({stamp}{'' if n == 1 else '-' + str(n)}){ext}"
        n += 1
    return cand


def do_delete(name):
    """받은 파일 하나를 휴지통으로 옮김. 돌려주는 값: (HTTP 코드, 안내 또는 None, 휴지통 이름)."""
    if not _valid_listed_name(name):
        return 400, "잘못된 파일 이름이에요.", None
    path = os.path.join(DL_DIR, name)
    if not safe_path(path) or not os.path.isfile(path):
        return 404, "파일을 찾을 수 없어요. 이미 지워졌을 수 있어요. 목록을 새로고침해 주세요.", None
    with _RENAME_LOCK:
        if any(j.get("state") == "running" for j in list(JOBS.values())):
            return 409, "지금 받는 중인 영상이 있어요. 받기가 끝난 뒤 지워 주세요.", None
        os.makedirs(TRASH_DIR, mode=0o700, exist_ok=True)
        tname = _trash_name(name)
        dst = os.path.join(TRASH_DIR, tname)
        if not safe_path(dst):
            return 400, "잘못된 이름이에요.", None
        try:
            os.rename(path, dst)
        except OSError:
            return 500, "지우지 못했어요. 잠시 뒤 다시 시도해 주세요.", None
        mp = _load_map()
        orig = mp.pop(name, None)  # 원래 이름 기록도 같이 빼 둠(되돌리면 다시 붙임)
        if orig is not None:
            _save_map({k: v for k, v in mp.items() if os.path.isfile(os.path.join(DL_DIR, k))})
        ti = _load_trash()
        ti[tname] = {"name": name, "orig": orig, "t": int(time.time())}
        if not _save_trash(ti):  # 기록을 못 남기면 되돌릴 수 없으니 제자리로
            try:
                os.rename(dst, path)
            except OSError:
                pass
            if orig is not None:
                mp = _load_map()
                mp[name] = orig
                _save_map(mp)
            return 500, "지우지 못했어요. 잠시 뒤 다시 시도해 주세요.", None
    return 200, None, tname


def do_restore(tname):
    """휴지통에서 되돌림. 돌려주는 값: (HTTP 코드, 안내 또는 None, 되돌린 이름)."""
    if not _valid_listed_name(tname):
        return 400, "잘못된 파일 이름이에요.", None
    with _RENAME_LOCK:
        ti = _load_trash()
        e = ti.get(tname)
        if not isinstance(e, dict):
            return 404, "휴지통에서 찾을 수 없어요. 이미 되돌렸거나 7일이 지나 지워졌어요.", None
        src = os.path.join(TRASH_DIR, tname)
        name = e.get("name", "")
        if not _valid_listed_name(name) or not safe_path(src) or not os.path.isfile(src):
            ti.pop(tname, None)
            _save_trash(ti)
            return 404, "휴지통에서 찾을 수 없어요. 이미 지워졌어요.", None
        dst = os.path.join(DL_DIR, name)
        if os.path.lexists(dst):
            return 409, "같은 이름의 파일이 이미 있어서 되돌릴 수 없어요. 그 파일 이름을 바꾼 뒤 다시 해 주세요.", None
        try:
            os.rename(src, dst)
        except OSError:
            return 500, "되돌리지 못했어요. 잠시 뒤 다시 시도해 주세요.", None
        if e.get("orig") is not None:
            mp = _load_map()
            mp[name] = e["orig"]
            _save_map(mp)
        ti.pop(tname, None)
        _save_trash(ti)
    return 200, None, name


def trash_cleanup(now=None):
    """7일 지난 휴지통 파일을 조용히 지워요. 알 수 없는 파일은 건드리지 않아요."""
    now = now or time.time()
    with _RENAME_LOCK:
        ti = _load_trash()
        changed = False
        for tname, e in list(ti.items()):
            if now - (e.get("t") or 0) < TRASH_KEEP_SEC:
                continue
            try:
                os.unlink(os.path.join(TRASH_DIR, tname))
            except FileNotFoundError:
                pass
            except OSError:
                continue
            ti.pop(tname, None)
            changed = True
        if changed:
            _save_trash(ti)


def trash_cleaner():
    while True:
        try:
            trash_cleanup()
        except Exception:
            pass
        time.sleep(3600)


def do_rename(old, new_stem):
    """받은 파일을 같은 폴더 안에서만 이름 바꾸기. 돌려주는 값: (HTTP 코드, 안내 또는 None, 새 이름)."""
    if (not old or old != os.path.basename(old) or "/" in old or "\\" in old
            or old.startswith(".") or "\x00" in old):
        return 400, "잘못된 파일 이름이에요.", None
    path = os.path.join(DL_DIR, old)
    if not safe_path(path) or not os.path.isfile(path):
        return 404, "파일을 찾을 수 없어요. 이미 지워졌거나 이름이 바뀌었을 수 있어요. 목록을 새로고침해 주세요.", None
    with _RENAME_LOCK:
        if any(j.get("state") == "running" for j in list(JOBS.values())):
            return 409, "지금 받는 중인 영상이 있어요. 받기가 끝난 뒤 이름을 바꿔 주세요.", None
        return _apply_rename(old, new_stem)


def _apply_rename(old, new_stem):
    """이름 바꾸기 실제 작업. 호출하는 쪽이 _RENAME_LOCK 을 잡고 있어야 해요(받기 끝난 뒤 이름 정하기도 여기로 와요)."""
    path = os.path.join(DL_DIR, old)
    target, msg = rename_target(old, new_stem)
    if msg:
        return 400, msg, None
    if target == old:
        return 200, None, old
    dst = os.path.join(DL_DIR, target)
    if not safe_path(dst):
        return 400, "잘못된 이름이에요.", None
    try:
        # 덮어쓰지 않는 방식: 새 이름으로 링크(이미 있으면 실패) 만든 뒤 옛 이름을 지움
        os.link(path, dst)
    except FileExistsError:
        return 409, "같은 이름의 파일이 이미 있어요. 다른 이름을 넣어 주세요.", None
    except OSError:
        return 500, "이름을 바꾸지 못했어요. 잠시 뒤 다시 시도해 주세요.", None
    try:
        os.unlink(path)
    except OSError:
        try:
            os.unlink(dst)  # 옛 이름을 못 지우면 새 링크를 되돌려 두 이름이 남지 않게
        except OSError:
            pass
        return 500, "이름을 바꾸지 못했어요. 잠시 뒤 다시 시도해 주세요.", None
    mp = _load_map()  # 원래 이름 기록: 처음 바꾼 것만 원래 이름으로 남기고, 원래 이름으로 돌아오면 기록을 지움
    orig = mp.pop(old, old)
    if target != orig:
        mp[target] = orig
    _save_map({k: v for k, v in mp.items() if os.path.isfile(os.path.join(DL_DIR, k))})
    return 200, None, target


MEDIA_EXTS = (".mp4", ".mp3", ".webm", ".mkv", ".m4a")


def clean_stem_for_download(s):
    """받기 시작 때 입력한 이름을 검사. 확장자는 받은 뒤 실제 것으로 붙이니 떼고 봄. 돌려주는 값: (이름 또는 None, 안내 또는 None)."""
    s = (s or "").strip()
    low = s.lower()
    for e in MEDIA_EXTS:
        if low.endswith(e):
            s = s[: -len(e)]
            break
    return check_stem(s, "")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        h = self.headers.get("Host", "").rsplit(":", 1)[0].strip("[]")
        return host_allowed(h)

    def _authed(self):
        if not PASSWORD:
            return True
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ytdl" and hmac.compare_digest(v, TOKEN):
                return True
        return False

    def _origin_ok(self):
        o = self.headers.get("Origin")
        if not o:
            return True
        oh = urlparse(o).hostname or ""
        hh = self.headers.get("Host", "").rsplit(":", 1)[0].strip("[]")
        return oh == hh and host_allowed(oh)

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "허용되지 않는 접속입니다."}, 403)
        u = urlparse(self.path)
        if u.path == "/alive.gif":  # 맥이 깨어 있는지 확인용 · 로그인 예외 · 아무 정보 없음
            self.send_response(200)
            self.send_header("Content-Type", "image/gif")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(ALIVE_GIF)))
            self.end_headers()
            return self.wfile.write(ALIVE_GIF)
        if not self._authed():
            if u.path in ("/", "/index.html"):
                b = open(os.path.join(BASE, "login.html"), "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")  # 옛 화면이 캐시로 남아 옛 동작을 하지 않게
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                return self.wfile.write(b)
            return self._json({"error": "로그인이 필요해요."}, 401)
        if u.path in ("/", "/index.html"):
            b = open(os.path.join(BASE, "index.html"), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")  # 옛 화면이 캐시로 남아 옛 동작을 하지 않게
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        if u.path == "/api/status":
            j = JOBS.get(parse_qs(u.query).get("id", [""])[0])
            return self._json(job_public(j) if j else {"state": "error", "error": "작업을 찾을 수 없어요."}, 200 if j else 404)
        if u.path == "/api/jobs":  # 새로고침해도 진행 · 완료 줄을 다시 그리도록 최근 것만 돌려줌
            return self._json({"jobs": [dict(job_public(j), id=jid) for jid, j in list(JOBS.items())[-10:]]})
        if u.path == "/api/ytdlp":
            return self._json({k: YTDLP_INFO[k] for k in ("installed", "latest", "outdated", "checked")})
        if u.path == "/api/files":
            fs = [f for f in os.listdir(DL_DIR) if not f.startswith(".") and os.path.isfile(os.path.join(DL_DIR, f))]
            fs.sort(key=lambda f: -os.path.getmtime(os.path.join(DL_DIR, f)))
            rmap = _load_map()
            return self._json({"files": [dict({"name": f, "size": os.path.getsize(os.path.join(DL_DIR, f))},
                                              **({"orig": rmap[f]} if rmap.get(f, f) != f else {})) for f in fs[:30]]})
        if u.path.startswith("/files/"):
            name = unquote(u.path[7:])
            path = os.path.join(DL_DIR, name)
            if "/" in name or name.startswith(".") or not safe_path(path) or not os.path.isfile(path):
                return self._json({"error": "파일을 찾을 수 없어요."}, 404)
            size = os.path.getsize(path)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
            self.end_headers()
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
            return
        self._json({"error": "없는 주소예요."}, 404)

    def do_POST(self):
        if not self._host_ok() or not self._origin_ok():
            return self._json({"error": "허용되지 않는 접속입니다."}, 403)
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self._json({"error": "잘못된 요청이에요."}, 400)
        if n < 0 or n > 10000:  # 음수·너무 큰 본문은 읽지 않고 거절
            return self._json({"error": "잘못된 요청이에요."}, 400)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self._json({"error": "잘못된 요청이에요."}, 400)
        if self.path == "/login":
            ip = self.client_address[0]
            if ip == "127.0.0.1":  # Funnel(프록시)을 거쳐 온 요청이면 프록시가 덧붙인 마지막 주소(실제 접속자)만 씀
                hops = [x.strip() for x in (self.headers.get("X-Forwarded-For") or "").split(",") if x.strip()]
                ip = hops[-1] if hops else ip
            now = time.time()
            cnt, first, locked_until = FAILS.get(ip, (0, 0, 0))
            if now < locked_until:
                return self._json({"error": "너무 많이 틀렸어요. 15분 뒤에 다시 시도해 주세요."}, 429)
            if PASSWORD and hmac.compare_digest(str(data.get("password", "")).encode(), PASSWORD.encode()):
                FAILS.pop(ip, None)
                b = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", f"ytdl={TOKEN}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000" + ("; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""))
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                return self.wfile.write(b)
            # 틀린 시도: 값은 기록하지 않고 횟수만 셈. 틀릴 때마다 1초 쉬게 해서 무차별 대입을 느리게 함
            time.sleep(1)
            if now - first > 600:
                cnt, first = 0, now
            cnt += 1
            if len(FAILS) >= FAILS_MAX and ip not in FAILS:
                FAILS.clear()
            if cnt >= 5:
                FAILS[ip] = (0, now, now + 900)
            else:
                FAILS[ip] = (cnt, first, 0)
            return self._json({"error": "비밀번호가 틀렸어요."}, 401)
        if not self._authed():
            return self._json({"error": "로그인이 필요해요."}, 401)
        if self.path == "/api/delete":
            code, msg, tname = do_delete(str(data.get("name", "")))
            return self._json({"error": msg} if msg else {"trash": tname}, code)
        if self.path == "/api/restore":
            code, msg, name = do_restore(str(data.get("trash", "")))
            return self._json({"error": msg} if msg else {"name": name}, code)
        if self.path == "/api/rename":
            code, msg, newname = do_rename(str(data.get("old", "")), str(data.get("name", "")))
            return self._json({"error": msg} if msg else {"name": newname}, code)
        if self.path == "/api/cancel":  # 진행 중 받기 취소(id 는 이 서버가 만든 작업 번호만 찾음 · 경로로 쓰지 않음)
            code, msg = cancel_job(str(data.get("id", "")))
            return self._json({"error": msg} if msg else {"ok": True}, code)
        url = str(data.get("url", "")).strip()
        try:
            if (urlparse(url).hostname or "").lower() in YT_HOSTS:
                url = canon_youtube(url)  # &list= · &index= 는 버리고 영상 주소 하나로
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        if not valid_url(url):
            return self._json({"error": "받을 수 있는 주소는 유튜브(watch?v= · youtu.be · shorts) · 틱톡(@사용자/video/번호 · vm.tiktok.com 짧은 링크) · 인스타그램(reel · p 공개 주소) · 빌리빌리(bilibili.com/video/BV… · b23.tv 짧은 링크) · 엑스(x.com/…/status/번호) · 페이스북(공개 영상 주소 · fb.watch 짧은 링크)뿐이에요."}, 400)
        try:
            url = normalize_url(url)  # 틱톡 짧은 링크는 최종 영상 주소로 바꿔서 다시 검사
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        if self.path == "/api/info":
            try:
                return self._json(run_info(url))
            except (yt_gate.Cooldown, yt_gate.Busy) as e:
                return self._json({"error": str(e)}, 429)
            except subprocess.TimeoutExpired:
                log_fail("조회", "timeout", "timeout")
                return self._json({"error": "정보를 가져오는 데 너무 오래 걸려요. 잠시 뒤 다시 시도해 주세요."}, 500)
            except ToolError as e:
                return self._json({"error": str(e)}, 500)  # 이미 쉬운 말 · 다시 바꾸지 않음
            except Exception as e:
                log_fail("조회", str(e), "other")
                return self._json({"error": friendly_error(str(e))}, 500)
        if self.path == "/api/download":
            q = data.get("quality", "best")
            if q not in QUALITIES:
                return self._json({"error": "화질 값이 올바르지 않아요."}, 400)
            if BILI_BLOCKED and (urlparse(url).hostname or "").lower() in BILI_HOSTS:
                return self._json({"error": BILI_BLOCKED_MSG}, 400)
            if yt_gate.is_youtube(url):
                try:
                    yt_gate.check()  # 쉬는 중이면 아예 요청을 만들지 않아요
                except yt_gate.Cooldown as e:
                    return self._json({"error": str(e)}, 429)
            custom = None  # 사용자가 정한 파일 이름(확장자 제외 · 받은 뒤 실제 확장자 붙임)
            raw = data.get("filename")
            if raw is not None and str(raw).strip():
                custom, msg = clean_stem_for_download(str(raw))
                if msg:
                    return self._json({"error": msg}, 400)
                if any(os.path.splitext(f)[0] == custom for f in os.listdir(DL_DIR) if not f.startswith(".")):
                    return self._json({"error": "같은 이름의 파일이 이미 있어요. 다른 이름을 넣어 주세요."}, 409)
            with ACTIVE_LOCK:
                if ACTIVE["n"] >= ACTIVE_MAX:
                    return self._json({"error": "받기가 너무 많이 쌓였어요. 몇 개가 끝난 뒤 다시 눌러 주세요."}, 429)
                ACTIVE["n"] += 1
            jid = uuid.uuid4().hex[:12]
            if custom:  # 진행 줄 제목 = 정한 이름 + 확장자(받은 뒤 실제 확장자로 바뀜)
                shown = custom + (".mp3" if q == "mp3" else ".mp4")
            else:
                shown = re.sub(r"[\x00-\x1f]", " ", str(data.get("title", "")))[:200].strip() or "다운로드"
            JOBS[jid] = {"state": "running", "percent": 0, "speed": "", "eta": "", "stage": "", "custom": custom,
                         "title": shown, "quality": q}
            try:
                threading.Thread(target=worker, args=(jid, url, q), daemon=True).start()
            except Exception:
                with ACTIVE_LOCK:
                    ACTIVE["n"] -= 1
                raise
            return self._json({"id": jid})
        self._json({"error": "없는 주소예요."}, 404)


if __name__ == "__main__":
    # 항상 이 컴퓨터(127.0.0.1)에만 연다. 밖에서는 Tailscale Funnel 주소로만 들어온다(암호화 + 비밀번호).
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"이 컴퓨터에서: http://localhost:{PORT}", flush=True)
    if PASSWORD:
        print(f"비밀번호 출처: {PASSWORD_SOURCE}", flush=True)
        print("밖에서는 https://macbook-pro.tail7096fd.ts.net 로 접속하세요(비밀번호 필요).", flush=True)
    else:
        print("비밀번호를 입력하지 않아 이 컴퓨터에서만 열립니다.", flush=True)
    print("끄려면 이 창을 닫거나 Ctrl+C", flush=True)
    threading.Thread(target=ytdlp_checker, daemon=True).start()
    threading.Thread(target=trash_cleaner, daemon=True).start()  # 휴지통 7일 정리(조용히)
    srv.serve_forever()
