"""추적할 채널 목록을 읽는 곳 (여기 한 곳에만 모아 둠).

둘 다 읽어서 합쳐요(같은 주소는 한 번만):
1) account_tracker/channels.txt — 한 줄에 채널 주소 하나 · '#' 줄은 메모
2) 구글 시트 — account_tracker/sheet_url.txt 에 시트 주소 한 줄(또는 환경 변수 CHANNELS_CSV_URL)
   - '파일 → 공유 → 웹에 게시 → CSV' 주소(…/pub?output=csv) 를 넣는 게 가장 확실해요.
   - 일반 시트 주소(…/spreadsheets/d/<id>/edit#gid=0)도 '링크가 있는 모든 사용자 보기'면 CSV 주소로 바꿔 읽어요.
   - 시트의 'url' · '주소' · '채널' · 'channel' 열(없으면 첫 열)을 읽어요. 다른 열(메모 등)은 무시해요.
   - '우리팀' 열에 아무 값(예: O)이 있으면 우리 팀 채널로 표시해요.
   시트를 못 읽어도 channels.txt 는 그대로 쓰고, 문제는 화면에 알려요.
우리 팀 채널: channels.txt 에서는 줄 앞에 '우리팀:' 을 붙여요.
TikTok · Instagram 주소도 channels.txt 에 적을 수 있어요(화면의 '채널 · 계정 주소 넣기'). 지금은 저장만 하고 수집하지 않아요
(유료 도구 Apify 승인 전) — read_channels() 에서는 빠지고 read_others() 로 읽어요.
화면에서 넣은 줄 바로 위에는 '# 직접 추가 YYYY-MM-DD · 메모' 줄이 붙어요(빼기 할 때 같이 지워요).
"""
import contextlib
import csv
import fcntl
import functools
import io
import tempfile
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHANNELS_TXT = HERE / "channels.txt"
SHEET_TXT = HERE / "sheet_url.txt"


def sheet_url():
    if os.environ.get("CHANNELS_CSV_URL"):
        return os.environ["CHANNELS_CSV_URL"].strip()
    if SHEET_TXT.exists():
        for ln in SHEET_TXT.read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.strip().startswith("#"):
                return ln.strip()
    return ""


def csv_url(url):
    """구글 시트 주소 → CSV 로 받을 수 있는 주소"""
    if "docs.google.com/spreadsheets" not in url or "output=csv" in url or "format=csv" in url:
        return url
    m = re.search(r"/spreadsheets/d/(e/)?([\w-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    if m.group(1):  # 웹에 게시한 주소(/d/e/…/pubhtml)
        return f"https://docs.google.com/spreadsheets/d/e/{m.group(2)}/pub?output=csv" + (f"&gid={gid.group(1)}" if gid else "")
    return f"https://docs.google.com/spreadsheets/d/{m.group(2)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")


OWN_PREFIX = re.compile(r"^(우리팀|우리 팀|own|mine)\s*[:：]\s*", re.I)


def _from_txt():
    if not CHANNELS_TXT.exists():
        return []
    out = []
    for ln in CHANNELS_TXT.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        own = bool(OWN_PREFIX.match(ln))
        out.append((OWN_PREFIX.sub("", ln).strip(), own))
    return out


def _from_csv(url):
    with urllib.request.urlopen(csv_url(url), timeout=30) as r:
        ctype = r.headers.get("Content-Type", "")
        text = r.read().decode("utf-8-sig", "replace")
    if "html" in ctype or text.lstrip().startswith("<"):
        raise RuntimeError("시트가 공개돼 있지 않아요('웹에 게시' 또는 '링크가 있는 모든 사용자 보기'로 바꿔 주세요).")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    head = [h.strip().lower() for h in rows[0]]
    col = next((i for i, h in enumerate(head) if h in ("url", "주소", "채널", "channel", "채널 주소")), None)
    own_col = next((i for i, h in enumerate(head) if h in ("우리팀", "우리 팀", "own")), None)
    body = rows[1:] if col is not None else rows
    col = col or 0
    out = []
    for r in body:
        if len(r) <= col or not r[col].strip() or r[col].strip().startswith("#"):
            continue
        own = own_col is not None and len(r) > own_col and bool(r[own_col].strip())
        out.append((OWN_PREFIX.sub("", r[col].strip()), own or bool(OWN_PREFIX.match(r[col].strip()))))
    return out


def parse(entry):
    """채널 주소 → ('handle', '@이름') / ('id', 'UC…') / ('user', '옛 이름') / None"""
    s = entry.strip()
    m = re.search(r"/channel/(UC[\w-]{20,})", s) or re.fullmatch(r"(UC[\w-]{20,})", s)
    if m:
        return ("id", m.group(1))
    m = re.search(r"/(@[^/?#\s]+)", s) or re.fullmatch(r"(@[^/?#\s]+)", s)
    if m:
        return ("handle", urllib.parse.unquote(m.group(1)))
    m = re.search(r"/(?:user|c)/([^/?#\s]+)", s)
    if m:
        return ("user", urllib.parse.unquote(m.group(1)))
    return None


# ───────── 화면에서 넣기 · 빼기 (server.py 가 씀 · 한 번에 하나) ─────────
LIST_MAX = 600   # (2026-12-07 구독 채널 237개 → 300 · 팀 TikTok 167곳을 더하며 → 600) 직접 넣는 목록 전체 상한(channels.txt + 구글 시트 · YouTube + TikTok + Instagram)
try:  # 12/16: Instagram 상한이 150 넘게 늘어난 만큼만 같이 늘림(igcap.py · YouTube · TikTok 몫은 그대로)
    import igcap as _igcap
    LIST_MAX += _igcap.list_extra()
except Exception:  # noqa: BLE001
    pass
ADDED_TAG = "# 직접 추가 "
IG_RESERVED = {"p", "reel", "reels", "explore", "stories", "accounts", "direct", "tv", "about", "developer", "legal"}


def platform(entry):
    """주소 → ('youtube', ('handle'|'id', 값)) / ('tiktok', '@이름') / ('instagram', '이름') / ('bilibili'|'douyin', 주소) / None"""
    s = (entry or "").strip()
    if "%" in s:  # 퍼센트로 바뀐 한글 핸들(@%EB%A1%9C… → @로…) · 12/8 총괄
        s = urllib.parse.unquote(s)
    # 짧은 공유 주소(12/8 · 총괄): b23.tv · v.douyin.com 은 우리가 열지 않아요 → 그대로 비서 읽기 목록(비서가 열어 원래 주소로 바꿈)
    m = re.fullmatch(r"(?:https?://)?b23\.tv/([A-Za-z0-9]{4,20})/?(?:[?#].*)?", s)
    if m:
        return ("bilibili", f"https://b23.tv/{m.group(1)}")
    m = re.fullmatch(r"(?:https?://)?v\.douyin\.com/([A-Za-z0-9_-]{4,20})/?(?:[?#].*)?", s)
    if m:
        return ("douyin", f"https://v.douyin.com/{m.group(1)}/")
    # 빌리빌리 · 도우인(2026-12-08): API 안 씀 → 읽기 목록으로만(learnlog.queue_read) · 값 = 깨끗한 주소(뒤 ? 꼬리 뺌)
    m = re.fullmatch(r"(?:https?://)?(?:(?:m\.)?space\.bilibili\.com/(?:[A-Za-z]{2}(?:-[A-Za-z]{2,4})?/)?|m\.bilibili\.com/space/)([0-9]{1,20})(?:[/?#].*)?", s)  # 언어 칸(zh-Hans/ · en/) · 모바일 m.bilibili.com/space/ 도(12/8 사용자 오류 신고)
    if m:
        return ("bilibili", f"https://space.bilibili.com/{m.group(1)}")
    m = re.fullmatch(r"(?:https?://)?(?:www\.)?douyin\.com/user/([A-Za-z0-9_-]{4,120})/?(?:[?#].*)?", s)
    if m:
        return ("douyin", f"https://www.douyin.com/user/{m.group(1)}")
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?tiktok\.com/(@[A-Za-z0-9._]{2,24})/?(?:[?#].*)?", s)
    if m:
        return ("tiktok", m.group(1))
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?instagram\.com/((?=[A-Za-z0-9._]*[A-Za-z0-9])[A-Za-z0-9._]{1,30})(?:/(?:reels|tagged|feed|guides|igtv))?/?(?:[?#].*)?", s)
    if m and m.group(1).lower() not in IG_RESERVED:
        return ("instagram", m.group(1))
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/channel/(UC[\w-]{22})(?:[/?#].*)?", s) or re.fullmatch(r"(UC[\w-]{22})", s)
    if m:
        return ("youtube", ("id", m.group(1)))
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/(@[\w.\-·]{3,100})/?(?:[/?#].*)?", s) or re.fullmatch(r"(@[\w.\-·]{3,100})", s)
    if m:
        return ("youtube", ("handle", m.group(1)))
    return None


_INVIS = re.compile(r"[\x00-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]")


_CTRL = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def clean_name(s):
    """이름 정리(12/8 · @angel404 이름이 U+200C 하나): 제어문자 · 방향 바꾸기 글자는 빼고, 보이는 글자가 하나도 없으면 None(→ 화면은 @핸들).
    이모지 잇기(ZWJ) · 모양 고르기(FE0F) 같은 글자는 보이는 글자와 같이 있으면 그대로 둬요."""
    if not isinstance(s, str):
        return None
    t = _CTRL.sub("", s).strip()
    return t if _INVIS.sub("", t).strip() else None


YT_RESERVED = {"watch", "shorts", "playlist", "feed", "results", "channel", "c", "user", "embed", "live", "hashtag", "gaming", "premium",
               "account", "about", "t", "redirect", "signin", "logout", "upload", "music", "kids", "tv", "post", "source", "attribution_link",
               "supported_browsers", "howyoutubeworks", "creators", "ads", "new", "trending", "storefront", "s", "v", "e", "sw.js", "favicon.ico"}
YT_TAIL = r"(?:/(?:videos|shorts|featured|streams|playlists|about|community|podcasts))?/?(?:[?#].*)?"


def needs_lookup(entry):
    """바로 못 알아보고 한 번 물어야 하는 주소 → ('yt_c'|'yt_user'|'yt_legacy'|'tt_short', 값) 또는 None"""
    s = (entry or "").strip()
    if "%" in s:
        s = urllib.parse.unquote(s)
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/c/([^/?#\s]{1,100})" + YT_TAIL, s)
    if m:
        return ("yt_c", m.group(1))
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/user/([A-Za-z0-9_.-]{1,100})" + YT_TAIL, s)
    if m:
        return ("yt_user", m.group(1))
    m = re.fullmatch(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/([A-Za-z0-9_.-]{2,100})" + YT_TAIL, s)
    if m and m.group(1).lower() not in YT_RESERVED:
        return ("yt_legacy", m.group(1))
    m = re.fullmatch(r"(?:https?://)?(vt|vm)\.tiktok\.com/([A-Za-z0-9]{4,20})/?(?:[?#].*)?", s)
    if m:
        return ("tt_short", f"https://{m.group(1)}.tiktok.com/{m.group(2)}/")
    return None


def _yt_channel_id(path):
    """yt-dlp 로 채널 페이지 → UC… (할당량 0 · search.list 안 씀)"""
    import json as _json
    import shutil
    import subprocess
    ytdlp = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
    import scene_ai  # 유튜브 요청 공용 문지기(12/21) · 쉬는 중이면 쉬운 말로 알림(ValueError → 화면)
    u = "https://www.youtube.com/" + path
    try:
        r = scene_ai._yt_run([ytdlp, "--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--flat-playlist", "--playlist-items", "0",
                              "-J", "--no-warnings", "--", u], u, "info", 40, 30)
    except scene_ai.GateWait as e:
        raise ValueError(f"{e} — 채널 주소 확인은 그 뒤에 다시 넣어 주세요(UC 로 시작하는 채널 주소는 지금도 돼요).") from None
    if r.returncode != 0:
        return None
    try:
        d = _json.loads(r.stdout or "{}")
    except ValueError:
        return None
    for k in ("channel_id", "id"):
        v = d.get(k)
        if isinstance(v, str) and re.fullmatch(r"UC[\w-]{22}", v):
            return v
    return None


def _yt_for_username(name):
    """옛 /user/ 이름 → channels.list forUsername(1단위 · '이름 확인'과 같은 하루 50번 몫)"""
    import collect
    from yt import YT
    c = collect.open_db()
    try:
        yt = YT(c, bucket="peek")
        if yt.used("peek:channels")[0] >= 50:
            return None
        it = collect.fetch_channel(yt, "user", name)
        return it.get("id") if it else None
    finally:
        c.close()


def _tt_follow(url):
    """vt · vm.tiktok.com → 넘겨주기만 따라가(최대 3번 · tiktok.com 안에서만) @계정"""
    class _No(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(_No)
    for _ in range(3):
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})
        try:
            with op.open(req, timeout=10) as r:
                return None  # 넘겨주지 않음
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if 300 <= e.code < 400 else None
        except OSError:
            return None
        if not loc:
            return None
        url = urllib.parse.urljoin(url, loc)
        h = (urllib.parse.urlsplit(url).hostname or "").lower()
        if not (h == "tiktok.com" or h.endswith(".tiktok.com")) or urllib.parse.urlsplit(url).scheme != "https":
            return None
        m = re.match(r"https://(?:www\.|m\.)?tiktok\.com/(@[A-Za-z0-9._]{2,24})(?:[/?#]|$)", url)
        if m:
            return m.group(1)
    return None


_NET = __import__("threading").BoundedSemaphore(2)  # 밖에 묻는 주소 바꾸기는 한 번에 2개까지(보안 점검 12/8)


def resolve(entry):
    """주소를 바로 알아볼 수 있는 모양으로(12/8 · 총괄 · 학습 칸): 이미 알아보면 그대로 · /c/ · /user/ · 옛 맞춤 주소 → channel/UC… ·
    vt · vm.tiktok.com → tiktok.com/@이름. 못 바꾸면 ValueError(쉬운 말)."""
    if platform(entry):
        return entry.strip()
    q = needs_lookup(entry)
    if not q:
        return (entry or "").strip()
    kind, v = q
    if not _NET.acquire(timeout=20):
        raise ValueError("주소 확인이 밀려 있어요. 잠시 뒤 다시 해 주세요.")
    try:
        return _resolve_net(kind, v)
    finally:
        _NET.release()


def _resolve_net(kind, v):
    if kind == "tt_short":
        h = _tt_follow(v)
        if not h:
            raise ValueError("TikTok 짧은 주소를 열었지만 계정 주소가 나오지 않았어요. 앱에서 프로필 → 공유 → 링크 복사로 tiktok.com/@이름 주소를 넣어 주세요.")
        return f"https://www.tiktok.com/{h}"
    path = {"yt_c": "c/", "yt_user": "user/", "yt_legacy": ""}[kind] + urllib.parse.quote(v, safe="._-")
    cid = _yt_channel_id(path) or (_yt_for_username(v) if kind == "yt_user" else None)
    if not cid:
        raise ValueError("YouTube 에서 이 채널을 찾지 못했어요. 채널 화면의 youtube.com/@이름 주소로 넣어 주세요.")
    return f"https://www.youtube.com/channel/{cid}"


def canonical(kind, value):
    if kind in ("bilibili", "douyin"):
        return value
    if kind == "tiktok":
        return f"https://www.tiktok.com/{value}"
    if kind == "instagram":
        return f"https://www.instagram.com/{value}/"
    k, v = value
    return f"https://www.youtube.com/channel/{v}" if k == "id" else f"https://www.youtube.com/{v}"


def _key(entry):
    """같은 주소인지 견줄 열쇠(대소문자 무시)"""
    e = OWN_PREFIX.sub("", entry.strip())
    p = platform(e)
    if p:
        v = p[1] if p[0] != "youtube" else p[1][1]
        return (p[0], v.lower())
    q = parse(e)
    return ("youtube", q[1].lower()) if q else None


def _lines():
    return CHANNELS_TXT.read_text(encoding="utf-8").splitlines() if CHANNELS_TXT.exists() else []


@contextlib.contextmanager
def list_lock():
    """channels.txt 읽고-고치고-쓰기를 여러 작업(서버 · 정기 수집 · 비서 파일 받기)이 겹치지 않게(12/8 보안 점검 · 같은 작업 안에서는 다시 잡아도 됨)"""
    if getattr(_LL, "depth", 0):
        _LL.depth += 1
        try:
            yield
        finally:
            _LL.depth -= 1
        return
    with open(str(CHANNELS_TXT) + ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _LL.depth = 1
        try:
            yield
        finally:
            _LL.depth = 0
            fcntl.flock(f, fcntl.LOCK_UN)


import threading as _th
_LL = _th.local()


def _locked(fn):
    @functools.wraps(fn)
    def w(*a, **k):
        with list_lock():
            return fn(*a, **k)
    return w


def _write(lines):
    fd, tp = tempfile.mkstemp(dir=str(CHANNELS_TXT.parent), prefix=".channels.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines).rstrip("\n") + "\n")
        os.replace(tp, CHANNELS_TXT)
    except BaseException:
        try:
            os.unlink(tp)
        except OSError:
            pass
        raise


def list_count():
    n = sum(1 for ln in _lines() if ln.strip() and not ln.strip().startswith("#"))
    return n


@_locked
def add_entry(entry, own=False, memo=""):
    """검사 → channels.txt 끝에 추가. 반환 (종류, 저장한 주소, 값). 문제는 ValueError(쉬운 말)."""
    p = platform(entry)
    if p and p[0] in ("bilibili", "douyin"):
        raise ValueError("빌리빌리 · 도우인 주소는 목록이 아니라 비서 읽기 목록으로 가요.")
    if not p:
        raise ValueError("YouTube(@이름 · youtube.com/@이름 · youtube.com/channel/UC…), TikTok(tiktok.com/@이름), "
                         "Instagram(instagram.com/이름), 빌리빌리(space.bilibili.com/숫자 · m.bilibili.com/space/숫자), 도우인(douyin.com/user/…) 주소만 넣을 수 있어요.")
    url = canonical(*p)
    key = _key(url)
    for ln in _lines():
        if ln.strip() and not ln.strip().startswith("#") and _key(ln) == key:
            raise ValueError("이미 목록에 있는 주소예요.")
    if list_count() >= LIST_MAX:
        raise ValueError(f"목록은 {LIST_MAX}개까지예요. 안 보는 채널을 먼저 빼 주세요.")
    memo = re.sub(r"[\r\n#]+", " ", memo or "").strip()[:80]
    day = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
    lines = _lines()
    if lines and lines[-1].strip():
        lines.append("")
    lines += [ADDED_TAG + day + (" · " + memo if memo else ""), ("우리팀: " if own else "") + url]
    _write(lines)
    return p[0], url, p[1]


@_locked
def remove_entry(entry):
    """channels.txt 에서 그 주소 줄(과 바로 위 '# 직접 추가' 줄)을 지움. 반환: 지웠는지"""
    key = _key(entry)
    lines, out, gone = _lines(), [], False
    for ln in lines:
        if ln.strip() and not ln.strip().startswith("#") and _key(ln) == key:
            gone = True
            if out and out[-1].startswith(ADDED_TAG):
                out.pop()
            continue
        out.append(ln)
    if gone:
        _write(out)
    return gone


@_locked
def set_own(entry, own):
    key = _key(entry)
    lines, hit = _lines(), False
    for i, ln in enumerate(lines):
        if ln.strip() and not ln.strip().startswith("#") and _key(ln) == key:
            lines[i] = ("우리팀: " if own else "") + OWN_PREFIX.sub("", ln.strip())
            hit = True
    if hit:
        _write(lines)
    return hit


def read_list():
    """화면 '직접 넣은 목록'용: channels.txt 의 모든 주소 줄(+ 메모 · 추가한 날) + 구글 시트 줄(빼기는 시트에서)"""
    out, memo = [], None
    for ln in _lines():
        t = ln.strip()
        if not t:
            memo = None
            continue
        if t.startswith("#"):
            memo = t
            continue
        own = bool(OWN_PREFIX.match(t))
        e = OWN_PREFIX.sub("", t).strip()
        p = platform(e)
        added = memo[len(ADDED_TAG):].split(" · ", 1) if memo and memo.startswith(ADDED_TAG) else None
        out.append({"entry": e, "platform": p[0] if p else ("youtube" if parse(e) else None), "own": own, "source": "txt",
                    "added": added[0] if added else None, "memo": (added[1] if added and len(added) > 1 else
                                                                   (memo.lstrip("# ").strip() if memo and not added else None))})
        memo = None
    url = sheet_url()
    if url:
        try:
            for e, own in _from_csv(url):
                p = platform(e)
                out.append({"entry": e, "platform": p[0] if p else ("youtube" if parse(e) else None), "own": own,
                            "source": "sheet", "added": None, "memo": None})
        except Exception:
            pass
    return out


def read_others():
    """TikTok · Instagram 줄(저장만 · 수집 안 함)"""
    return [x for x in read_list() if x["platform"] in ("tiktok", "instagram")]


def read_channels(problems=None):
    """[(원래 적은 주소, ('handle'|'id'|'user', 값), 우리팀 여부), ...] — 알아볼 수 없는 줄은 값이 None.
    problems 리스트를 주면 시트를 못 읽은 까닭을 거기에 더해요."""
    entries = list(_from_txt())
    url = sheet_url()
    if url:
        try:
            entries += _from_csv(url)
        except Exception as e:  # 시트 문제로 수집 전체가 멈추지 않게
            if problems is not None:
                problems.append(f"구글 시트를 읽지 못해 channels.txt 만 썼어요: {str(e)[:150]}")
    seen, out = {}, []
    for e, own in entries:
        if (platform(e) or ("",))[0] in ("tiktok", "instagram"):
            continue  # TikTok · Instagram 은 저장만(수집 X)
        p = parse(e)
        key = p or e
        if key in seen:  # 같은 채널이 두 곳에 있으면 한 번만 · 어느 한 곳이라도 우리팀이면 우리팀
            if own:
                out[seen[key]] = (out[seen[key]][0], p, True)
            continue
        seen[key] = len(out)
        out.append((e, p, own))
    out.sort(key=lambda x: not x[2])  # 우리 팀 채널을 맨 위로
    return out
