#!/usr/bin/env python3
"""TikTok 댓글 분석 로컬 도구. 실행: python3 server.py  → http://127.0.0.1:8000
표준 라이브러리만 사용합니다. 비공식 웹 경로를 쓰므로 TikTok 쪽 변경 시 동작이 멈출 수 있습니다."""
import hashlib, hmac, heapq, secrets, json, os, re, shutil, subprocess, sys, threading, time, uuid, webbrowser
import urllib.request, urllib.parse, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "results")
os.makedirs(DATA, exist_ok=True)
PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "127.0.0.1")        # 클라우드에서는 0.0.0.0
ACCESS_KEY = os.environ.get("ACCESS_KEY", "")     # 설정하면 접속 키가 있어야 사용 가능
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TOP_N = 20                            # 결과로 내는 좋아요 상위 댓글 수
MEDIA_N = 20                          # 이미지 · 움짤 댓글만 따로 뽑는 좋아요 상위 수(2026-12-08)
RATIO, MIN_K, MAX_K = 0.01, 50, 150   # 검색 깊이 기준(빠른 모드가 이만큼의 상위권이 안정될 때까지 확인)
PATIENCE, MIN_PAGES = 10, 10          # 빠른 모드: 상위권 변화 없이 10페이지(약 500개) 지나면 중단

JOBS = {}
MAX_BODY = 64 * 1024                  # /api/start 본문 최대 크기
IMPORT_MAX = 1536 * 1024              # 북마클릿 댓글 묶음 최대 크기(댓글 300개)
MAX_RUNNING = 3                       # 동시에 돌리는 분석 수
AUTH_WIN, AUTH_LOCK = 600, 900        # 비밀번호 틀림 집계 10분 · 잠금 15분
AUTH_PER_IP, AUTH_MAX_IPS = 10, 5000  # 주소별 10번 틀리면 잠금 · 기록 표 크기 상한
AUTH_FAILS = {}                       # 주소 → [틀린 시각들]
AUTH_LOCKED = {}                      # 주소별 잠금 끝나는 시각
AUTH_MU = threading.Lock()
AUTH_SLOW = threading.Lock()          # 비밀번호 확인은 한 번에 하나씩 · 틀리면 1~2초 늦게 답함(전체 잠금 대신)
AUTH_QUEUE = threading.BoundedSemaphore(20)   # 확인 줄에 기다릴 수 있는 요청 수 상한


def is_web_url(url):
    """http(s) 주소(또는 스킴 없는 주소)만 허용. javascript: 등은 거절."""
    url = (url or "").strip()
    if not url or len(url) > 2000 or any(ch.isspace() for ch in url): return False
    if "://" in url: return url.lower().startswith(("https://", "http://"))
    return not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url)


def img_token(vid):
    """이미지 주소용 토큰(비밀번호 대신 · 영상마다 다름)."""
    return hmac.new(ACCESS_KEY.encode("utf-8"), vid.encode("utf-8"), "sha256").hexdigest()[:32] if ACCESS_KEY else ""


def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.geturl()


def host_is(url, *domains):
    """주소의 호스트 이름이 domains 중 하나(또는 그 하위 도메인)인지."""
    try:
        h = (urllib.parse.urlparse(url.strip() if "://" in url else "https://" + url.strip()).hostname or "").lower()
    except Exception:
        return False
    return any(h == d or h.endswith("." + d) for d in domains)


def resolve_video(url):
    """주소에서 영상 ID 추출. 짧은 링크는 리다이렉트를 따라감."""
    url = url.strip()
    if not is_web_url(url) or not host_is(url, "tiktok.com"):
        raise ValueError("TikTok 또는 YouTube 영상 주소가 아닙니다.")
    full = url if "://" in url else "https://" + url
    if not re.search(r"/video/(\d+)", full):
        _, full = http_get(full)              # 짧은 링크: 리다이렉트를 따라감
        if not host_is(full, "tiktok.com"):
            raise ValueError("주소에서 영상 ID를 찾지 못했습니다.")
    m = re.search(r"/(?:@([\w.\-]+)/)?video/(\d+)", full)
    if not m:
        raise ValueError("주소에서 영상 ID를 찾지 못했습니다.")
    # 저장·화면에 쓰는 주소는 입력값 대신 새로 만들어요(javascript: 등이 끼어들지 않게)
    return m.group(2), f"https://www.tiktok.com/@{m.group(1) or '_'}/video/{m.group(2)}"


def video_info(page_url):
    html, _ = http_get(page_url)
    m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html.decode("utf-8", "ignore"), re.S)
    if not m:
        return {}
    d = json.loads(m.group(1))
    it = d.get("__DEFAULT_SCOPE__", {}).get("webapp.video-detail", {}).get("itemInfo", {}).get("itemStruct", {}) or {}
    st = it.get("stats", {})
    return {
        "author": (it.get("author") or {}).get("uniqueId"),
        "desc": it.get("desc"),
        "created": it.get("createTime"),
        "duration": (it.get("video") or {}).get("duration"),
        "plays": int(st.get("playCount", 0) or 0),
        "likes": int(st.get("diggCount", 0) or 0),
        "comments": int(st.get("commentCount", 0) or 0),
    }


def fetch_page(vid, cursor):
    q = urllib.parse.urlencode({"aid": 1988, "count": 50, "cursor": cursor, "aweme_id": vid})
    raw, _ = http_get("https://www.tiktok.com/api/comment/list/?" + q)
    return json.loads(raw)


def first_url(obj):
    try:
        return (obj or {}).get("url_list", [None])[0]
    except Exception:
        return None


def _res_url(d):
    """해상도 칸(high → mid → low) 중 먼저 있는 주소 하나 · 2026-12-21 TikTok 이 스티커를 cmt_sticker_struct 로 바꿔 줌"""
    for r in ("high_resolution_url", "mid_resolution_url", "low_resolution_url"):
        u = first_url((d or {}).get(r)) if isinstance(d, dict) else None
        if u:
            return u
    return None


def parse_comment(c):
    imgs = []
    for i in c.get("image_list") or []:
        u = first_url(i.get("origin_url")) or first_url(i.get("crop_url"))
        if u:
            imgs.append(u)
    st = c.get("sticker") or {}
    ns = c.get("cmt_sticker_struct") or {}   # 새 방식(2026-12-21 확인): animated_url · static_url 안에 해상도별 주소
    u = c.get("user") or {}
    return {
        "cid": c.get("cid"), "likes": c.get("digg_count", 0), "replies": c.get("reply_comment_total", 0),
        "time": c.get("create_time"), "type": c.get("content_type"), "text": c.get("text", ""),
        "lang": c.get("comment_language"), "imgs": imgs,
        "sticker": first_url(st.get("static_url")) or _res_url(ns.get("static_url")),
        "stickerAnim": first_url(st.get("animate_url")) or _res_url(ns.get("animated_url")),
        "user": (u.get("unique_id") or u.get("nickname") or "")[:80] if isinstance(u, dict) else "",
    }


def sniff_ext(b):
    if b[:3] == b"\xff\xd8\xff": return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n": return "png"
    if b[:6] in (b"GIF87a", b"GIF89a"): return "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "webp"
    if b[4:8] == b"ftyp": return "heic"
    return "bin"


def is_anim(path):
    """움직이는 그림인지(GIF 여러 장 · 움직이는 WebP). 첫 부분만 읽어요."""
    try:
        with open(path, "rb") as f: h = f.read(4096)
    except OSError:
        return False
    if h[:6] in (b"GIF87a", b"GIF89a"):
        return True                         # GIF 는 움짤로 봐요
    return h[:4] == b"RIFF" and h[8:12] == b"WEBP" and b"ANIM" in h[12:64]


# 그림을 내려받아도 되는 곳(2026-12-08 · 플랫폼 그림 서버만 · 비서가 읽어 온 주소도 같은 목록으로 걸러요)
MEDIA_HOSTS = ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "ibyteimg.com",          # TikTok
               "ggpht.com", "googleusercontent.com", "ytimg.com",                                 # YouTube
               "cdninstagram.com", "fbcdn.net", "giphy.com",                                      # Instagram(+GIPHY 움짤)
               "douyinpic.com", "douyinstatic.com", "byteimg.com",                                # 도우인
               "twimg.com",                                                                       # X
               "hdslb.com", "biliimg.com")                                                        # 빌리빌리
MEDIA_MAX = 15 * 1024 * 1024


def media_ok(url):
    u = str(url or "")
    return u.startswith("https://") and len(u) <= 4000 and host_is(u, *MEDIA_HOSTS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if media_ok(newurl) else None


_MEDIA_OPENER = urllib.request.build_opener(_NoRedirect)


def save_media(url, folder, name):
    """미디어 저장. 브라우저가 못 여는 HEIC는 macOS sips로 JPG 변환. 허용한 그림 서버(https)만."""
    if not media_ok(url):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        with _MEDIA_OPENER.open(req, timeout=40) as r:
            if not media_ok(r.geturl()): return None
            b = r.read(MEDIA_MAX + 1)
        if len(b) > MEDIA_MAX: return None
    except Exception:
        return None
    ext = sniff_ext(b)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}.{ext}")
    with open(path, "wb") as f:
        f.write(b)
    if ext == "heic":
        out = os.path.join(folder, f"{name}.jpg")
        try:
            if subprocess.run(["sips", "-s", "format", "jpeg", path, "--out", out], capture_output=True).returncode == 0:
                os.remove(path)
                return os.path.basename(out)
        except FileNotFoundError:
            pass  # 리눅스 서버에는 sips가 없음 → 아래 pillow-heif 로 변환
        try:  # 12/21: Render(리눅스)에는 sips 가 없어 HEIC 그림이 변환 안 된 채 저장돼 화면에 '그림 사본이 지워졌어요' 로 보이던 것 고침
            import pillow_heif
            from PIL import Image
            pillow_heif.register_heif_opener()
            with Image.open(path) as im:
                im.convert("RGB").save(out, "JPEG", quality=90)
            os.remove(path)
            return os.path.basename(out)
        except Exception:
            pass  # 변환 도구가 없으면 원본(.heic) 그대로 둬요(사파리는 열 수 있어요)
    return os.path.basename(path)


# ---------------- Instagram ----------------
IG_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
IG_APP_ID = "936619743392459"
IG_COOKIE_FILE = os.path.join(HERE, "instagram_cookie.txt")


def ig_media_id(shortcode):
    n = 0
    for ch in shortcode:
        n = n * 64 + IG_ALPHA.index(ch)
    return str(n)


def ig_parse_url(url):
    m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url)
    if not m:
        raise ValueError("인스타그램 게시물/릴스 주소(…/p/코드, …/reel/코드)가 아닙니다.")
    return m.group(1)


def ig_headers():
    if not os.path.isfile(IG_COOKIE_FILE):
        raise RuntimeError("instagram_cookie.txt 파일이 없습니다. tiktok_tool 폴더에 만들고 로그인 쿠키를 넣어 주세요.")
    cookie = open(IG_COOKIE_FILE, encoding="utf-8").read().strip()
    m = re.search(r"csrftoken=([^;\s]+)", cookie)
    if "sessionid=" not in cookie:
        raise RuntimeError("instagram_cookie.txt에 sessionid가 없습니다.")
    h = {"User-Agent": UA, "Cookie": cookie, "X-IG-App-ID": IG_APP_ID,
         "X-Requested-With": "XMLHttpRequest", "Accept": "*/*", "Referer": "https://www.instagram.com/"}
    if m: h["X-CSRFToken"] = m.group(1)
    return h


def ig_get(path, headers):
    req = urllib.request.Request("https://www.instagram.com" + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError("인스타그램이 로그인을 거부했습니다(쿠키 만료 또는 차단). 쿠키를 새로 넣어 주세요.")
        if e.code == 429:
            raise RuntimeError("인스타그램 요청 제한(429)에 걸렸습니다. 잠시 후 다시 시도하세요.")
        raise


def ig_gif(c):
    """IG GIPHY 움짤 댓글의 그림 주소(없으면 None). IG 길은 2026-12 현재 꺼져 있어 시험 전."""
    try:
        g = c.get("giphy_media_info") or {}
        im = (g.get("first_party_cdn_proxied_images") or g.get("images") or {})
        for k in ("fixed_height", "original", "downsized"):
            v = im.get(k) or {}
            if str(v.get("url") or "").startswith("https://"):
                return v["url"]
    except Exception:
        pass
    return None


def run_instagram(J, url):
    code = ig_parse_url(url)
    mid = ig_media_id(code)
    H = ig_headers()
    J.update(state="running", msg="게시물 정보 확인 중", vid=mid)
    info = {}
    try:
        it = (ig_get(f"/api/v1/media/{mid}/info/", H).get("items") or [{}])[0]
        cap = (it.get("caption") or {}).get("text") if isinstance(it.get("caption"), dict) else None
        info = {"author": (it.get("user") or {}).get("username"), "desc": (cap or "")[:200],
                "created": it.get("taken_at"), "duration": it.get("video_duration"),
                "plays": int(it.get("play_count") or it.get("ig_play_count") or it.get("view_count") or 0),
                "likes": int(it.get("like_count") or 0), "comments": int(it.get("comment_count") or 0)}
    except RuntimeError:
        raise
    except Exception:
        pass
    total = info.get("comments") or 0
    J.update(total=total, msg="댓글 수집 중")
    got, min_id, pages = {}, None, 0
    while pages < 400 and not J.get("cancel"):
        q = "can_support_threading=true&permalink_enabled=false" + (f"&min_id={urllib.parse.quote(min_id)}" if min_id else "")
        j = ig_get(f"/api/v1/media/{mid}/comments/?{q}", H)
        for c in j.get("comments") or []:
            got[str(c.get("pk"))] = {"cid": str(c.get("pk")), "likes": c.get("comment_like_count", 0) or 0,
                                     "replies": c.get("child_comment_count", 0) or 0, "time": c.get("created_at"),
                                     "type": 1, "text": c.get("text", ""), "lang": None, "imgs": [],
                                     "sticker": None, "stickerAnim": ig_gif(c),
                                     "user": (c.get("user") or {}).get("username")}
        pages += 1
        J["collected"] = len(got)
        min_id = j.get("next_min_id")
        if not min_id or not j.get("comments"):
            break
        time.sleep(1.2)
    finish_job(J, "instagram", mid, f"https://www.instagram.com/p/{code}/", info, got)


def to_korean(text):
    """무료 구글 번역 웹 엔드포인트로 한국어 번역. 실패 시 None."""
    if not text or not text.strip(): return None
    q = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": "ko", "dt": "t", "q": text[:1800]})
    for attempt in range(5):
        try:
            req = urllib.request.Request("https://translate.googleapis.com/translate_a/single?" + q,
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode("utf-8"))
            out = "".join(seg[0] for seg in d[0] if seg and seg[0])
            src = d[2] if len(d) > 2 else ""
            return out, src
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return None


KEY_FILE = os.path.join(HERE, "anthropic_key.txt")
TRANSLATE_MODEL = os.environ.get("TRANSLATE_MODEL", "claude-sonnet-5-5")


def anthropic_key():
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not k and os.path.exists(KEY_FILE):
        k = open(KEY_FILE, encoding="utf-8").read().strip()
    return k


TR_SYSTEM = (
    "당신은 소셜미디어(유튜브·틱톡) 댓글을 한국어로 옮기는 전문 번역가입니다. 한국 20~30대가 실제로 쓰는 자연스러운 구어체로 번역하세요.\n"
    "규칙:\n"
    "1. 직역하지 말고 의도·뉘앙스·말투·감정의 세기를 살립니다. 문장이 길면 한국어로 자연스럽게 끊어 씁니다.\n"
    "2. 인터넷 은어·줄임말·밈은 뜻을 살린 한국어 표현으로 바꿉니다. 예: lol/lmao→ㅋㅋ/ㅋㅋㅋ, fr/no cap→진짜로/ㄹㅇ, "
    "lowkey→은근, highkey→대놓고, it's giving X→완전 X 느낌, slay/ate→찢었다, I'm dead/💀→웃겨 죽겠네, bro/bruh→(문맥에 맞게) 형/야/아니, "
    "W/L→개이득/망함, mid→별로, based→ㄹㅇ 맞말, cooked→끝났다, cooking→잘하고 있다, goat→역대급, ratio→(반박 댓글 맥락) 좋아요로 이김.\n"
    "3. 반어법·비꼼·농담은 한국어에서도 비꼼·농담으로 읽히게 옮깁니다(필요하면 '~네 참', 'ㅋ' 등으로 톤을 살림). 진지한 말로 바꾸지 않습니다.\n"
    "4. 이모지와 이모티콘(:( , xD 등)은 원래 위치에 그대로 둡니다. 이모지만 있는 댓글은 빈 문자열을 반환합니다.\n"
    "5. 고유명사(사람·채널·게임·브랜드·곡 이름)는 번역하지 않고, 한국에서 통용되는 표기가 있으면 그것을 씁니다(예: Minecraft→마인크래프트). "
    "@멘션, #해시태그, 링크, 숫자, 타임스탬프(1:23)는 그대로 둡니다.\n"
    "6. 오타·대소문자 강조(REALLY)·늘인 글자(sooo)는 의미와 강조를 살려 옮깁니다(예: 진짜, 너어무).\n"
    "7. 이미 한국어인 댓글은 ko를 빈 문자열로 둡니다.\n"
    "8. 각 댓글의 원문 언어를 ISO 639-1 두 글자 코드(en, es, ja, ko, pt, id 등)로 lang에 적습니다. 여러 언어가 섞이면 주된 언어를 씁니다.\n"
    "입력은 JSON 배열 [{\"i\":번호,\"t\":\"원문\"}] 이고, 출력은 같은 개수의 JSON 배열 [{\"i\":번호,\"ko\":\"번역\",\"lang\":\"en\"}] 만 출력하세요. 설명이나 코드블록은 쓰지 마세요.")


GEMINI_FILE = os.path.join(HERE, "gemini_key.txt")


def gemini_key():
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if not k and os.path.exists(GEMINI_FILE):
        k = open(GEMINI_FILE, encoding="utf-8").read().strip()
    return k


def gemini_translate(key, items, title):
    """구글 AI 스튜디오 무료 키(Gemini)로 번역."""
    body = ({
        "systemInstruction": {"parts": [{"text": TR_SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": f"영상 제목/설명(문맥 참고용): {title}\n\n댓글:\n" + json.dumps(items, ensure_ascii=False)}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}})
    last = None
    for model in [os.environ.get("GEMINI_MODEL"), "gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]:
        if not model: continue
        b = json.loads(json.dumps(body))
        if model.startswith("gemini-3") and not os.environ.get("GEMINI_FULL_THINKING"):
            b["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "low"}   # 번역엔 깊은 추론 불필요: 약 2배 빠름
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=json.dumps(b).encode("utf-8"),
            headers={"x-goog-api-key": key, "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode("utf-8"))
            txt = "".join(p_.get("text", "") for p_ in d["candidates"][0]["content"]["parts"])
            m = re.search(r"\[.*\]", txt, re.S)
            return {int(x["i"]): ((x.get("ko") or None), (x.get("lang") or "").lower()[:5] or None) for x in json.loads(m.group(0))}
        except urllib.error.HTTPError as e:
            last = RuntimeError(f"Gemini HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:150]}")
            if e.code in (400, 403): raise last       # 키 문제: 다른 모델도 같음
            if e.code == 429 and rkey_ok():           # 한도: 느린 예비 모델 대신 바로 Groq 로(2026-12-08)
                raise last
            # 429(모델별 한도 초과)·404·5xx: 다음 모델로
        except Exception as e:
            last = e
    raise last or RuntimeError("Gemini 실패")


GROQ_FILE = os.path.join(HERE, "groq_key.txt")


def groq_key():
    k = os.environ.get("GROQ_API_KEY", "").strip()
    if not k and os.path.exists(GROQ_FILE):
        k = open(GROQ_FILE, encoding="utf-8").read().strip()
    return k


def groq_translate(key, items, title):
    """Groq 무료 키(Llama 계열)로 번역. OpenAI 호환 형식."""
    last = None
    for model in [os.environ.get("GROQ_MODEL"), "llama-3.3-70b-versatile", "openai/gpt-oss-120b"]:
        if not model: continue
        body = json.dumps({"model": model, "temperature": 0.3, "messages": [
            {"role": "system", "content": TR_SYSTEM},
            {"role": "user", "content": f"영상 제목/설명(문맥 참고용): {title}\n\n댓글:\n" + json.dumps(items, ensure_ascii=False)}]}).encode("utf-8")
        req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=body,
                                     headers={"Authorization": "Bearer " + key, "content-type": "application/json",
                                              "User-Agent": "comment-analyzer/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.loads(r.read().decode("utf-8"))
            txt = d["choices"][0]["message"]["content"]
            m = re.search(r"\[.*\]", txt, re.S)
            return {int(x["i"]): ((x.get("ko") or None), (x.get("lang") or "").lower()[:5] or None) for x in json.loads(m.group(0))}
        except urllib.error.HTTPError as e:
            last = RuntimeError(f"Groq HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:150]}")
            if e.code in (401, 403, 429): raise last
        except Exception as e:
            last = e
    raise last or RuntimeError("Groq 실패")


def find_claude_cli():
    import glob
    p = shutil.which("claude")
    if p: return p
    c = glob.glob(os.path.expanduser("~/Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude"))
    c += [os.path.expanduser("~/.claude/local/claude"), os.path.expanduser("~/.local/bin/claude")]
    c = [x for x in c if os.path.exists(x)]
    def ver(x):
        m = re.search(r"claude-code/([\d.]+)/", x)
        return tuple(int(n) for n in m.group(1).split(".")) if m else (0,)
    return sorted(c, key=ver)[-1] if c else None


def cli_translate(cli, items, title, timeout=240):
    """구독 로그인된 Claude Code(claude -p)로 번역. API 요금 없이 구독 사용량에서 차감."""
    prompt = TR_SYSTEM + f"\n\n영상 제목/설명(문맥 참고용): {title}\n\n댓글:\n" + json.dumps(items, ensure_ascii=False)
    model = os.environ.get("CLAUDE_TRANSLATE_MODEL", "sonnet")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="ca-tr-") as cwd:   # 빈 폴더에서 실행(프로젝트 CLAUDE.md · 훅을 읽지 않게)
        r = subprocess.run([cli, "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}'],
                           input=prompt, capture_output=True, cwd=cwd, text=True, timeout=timeout)
    out = (r.stdout or "").strip()
    m = re.search(r"\[.*\]", out, re.S)
    if r.returncode != 0 or not m:
        raise RuntimeError("claude -p 실패: " + (out or r.stderr or "응답 없음")[:150])
    return {int(x["i"]): ((x.get("ko") or None), (x.get("lang") or "").lower()[:5] or None) for x in json.loads(m.group(0))}


def claude_translate(key, items, title):
    """items: [{'i':번호,'t':원문}] -> {번호: 한국어 or None}. 문맥(영상 제목)을 함께 주어 은어·밈을 자연스럽게 옮긴다."""
    system = ("당신은 소셜미디어 댓글 전문 번역가입니다. 각 댓글을 자연스럽고 생생한 한국어 구어체로 번역하세요. "
              "직역하지 말고 의도·뉘앙스·유머·말투를 살리며, 인터넷 은어·밈·줄임말·오타는 맥락에 맞게 풀어 옮기세요. "
              "이모지, 고유명사, 해시태그, @멘션은 유지합니다. 이미 한국어이거나 번역할 내용이 없으면 빈 문자열을 반환하세요. "
              "입력은 JSON 배열이고, 출력은 같은 개수의 JSON 배열 [{\"i\":번호,\"ko\":\"번역\"}] 만 출력하세요. 설명은 쓰지 마세요.")
    user = f"영상 제목/설명(문맥 참고용): {title}\n\n댓글:\n" + json.dumps(items, ensure_ascii=False)
    body = json.dumps({"model": TRANSLATE_MODEL, "max_tokens": 8000, "system": system,
                       "messages": [{"role": "user", "content": user}]}).encode("utf-8")
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read().decode("utf-8"))
    txt = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
    m = re.search(r"\[.*\]", txt, re.S)
    arr = json.loads(m.group(0))
    return {int(x["i"]): ((x.get("ko") or None), (x.get("lang") or "").lower()[:5] or None) for x in arr}


# ---- 맥 Claude 번역(2026-12-08 · Gemini 한도가 찼을 때 · 맥 구독 · 번역에만) ----
GEMINI_FULL = {"day": ""}
MAC_TR = {"down_until": 0.0, "why": ""}


def gemini_full_today():
    return False


def rkey_ok():
    return bool(groq_key())


def mac_secret():
    """Render ↔ 맥 번역 길 비밀값. MAC_SECRET(환경변수 · 맥은 mac_secret.txt)이 있으면 그것, 없으면 ACCESS_KEY 로 만든 임시 값."""
    v = os.environ.get("MAC_SECRET", "").strip()
    f = os.path.join(HERE, "mac_secret.txt")
    if not v and os.path.isfile(f):
        v = open(f, encoding="utf-8").read().strip()
    if v: return v
    return hmac.new(ACCESS_KEY.encode("utf-8"), b"mac-translate-v1", "sha256").hexdigest() if ACCESS_KEY else ""


def mac_wanted():
    return not EXT_ONLY and os.environ.get("MAC_TRANSLATE", "on") != "off" and bool(mac_secret())


def mac_tr_ready():
    return not EXT_ONLY and os.environ.get("MAC_TRANSLATE", "on") != "off" and bool(mac_secret()) and time.time() >= MAC_TR["down_until"]


MAC_ALIVE = {"t": 0.0, "ok": False}


def mac_alive(force=False):
    """맥이 깨어 있는지 3초 안에 확인(켜짐 60초 · 꺼짐 20초 기억). 자거나 꺼져 있으면 기다리지 않고 바로 다음 번역기로."""
    if not force and time.time() - MAC_ALIVE["t"] < (60 if MAC_ALIVE["ok"] else 20): return MAC_ALIVE["ok"]
    try:
        with urllib.request.urlopen(urllib.request.Request(EXT_MAC + "/health", headers={"User-Agent": "comment-analyzer/1.0"}), timeout=3) as r:
            ok = r.status == 200
    except Exception:
        ok = False
    MAC_ALIVE.update(t=time.time(), ok=ok)
    return ok


def mac_translate(items, title):
    """맥 Claude 번역(주 번역기). 잠깐 안 되면 몇 초 기다렸다 다시 해요(최대 3번).
    맥이 정말 꺼졌거나(건강 확인 실패) 하루 상한 · 비밀값 틀림일 때만 쉬고 다음 번역기로 넘겨요(12-08 · 총괄 지시)."""
    if time.time() < MAC_TR["down_until"]:
        raise RuntimeError("맥 번역 쉬는 중")
    if not mac_alive() and not mac_alive(force=True):
        MAC_TR.update(down_until=time.time() + 60, why="mac_off")
        raise RuntimeError("맥 번역 연결 안 됨")
    body = json.dumps({"items": [{"i": int(x["i"]), "t": str(x["t"])[:1500]} for x in items[:MACTR_MAX_ITEMS]],
                       "title": str(title or "")[:200]}, ensure_ascii=False).encode("utf-8")
    last = "맥 번역 실패"
    for n in range(3):
        if n: time.sleep(3 * n)              # 3초 · 6초 기다렸다 다시
        req = urllib.request.Request(EXT_MAC + "/api/ext/translate", data=body, method="POST",
                                     headers={"X-Mac-Secret": mac_secret(), "content-type": "application/json", "User-Agent": "comment-analyzer/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=MACTR_TIMEOUT + 20) as r:
                d = json.loads(r.read().decode("utf-8"))
            MAC_TR["why"] = ""
            return {int(x["i"]): ((x.get("ko") or None), (x.get("lang") or "").lower()[:5] or None)
                    for x in d.get("out") or [] if isinstance(x, dict) and str(x.get("i", "")).lstrip("-").isdigit()}
        except urllib.error.HTTPError as e:
            last = f"맥 번역 HTTP {e.code}"
            if e.code in (401, 403):             # 비밀값 어긋남: 10분 쉼(사용자가 Render 값을 고칠 때까지)
                MAC_TR.update(down_until=time.time() + 600, why="mac_auth"); break
            if e.code == 429:
                try: err = json.loads(e.read().decode("utf-8")).get("error")
                except Exception: err = ""
                if err == "limit_day":           # 하루 상한만 1시간 쉼
                    MAC_TR.update(down_until=time.time() + 3600, why="mac_limit"); break
            MAC_TR["why"] = "mac_busy"            # 바쁨 · 분 상한 · 502(claude 실패): 기다렸다 다시
        except Exception:
            last = "맥 번역 연결 안 됨"
            if not mac_alive(force=True):        # 정말 꺼졌을 때만 1분 쉼(다음 분석 때 다시 확인)
                MAC_TR.update(down_until=time.time() + 60, why="mac_off"); break
            MAC_TR["why"] = "mac_busy"
    raise RuntimeError(last)


MACTR_MAX_ITEMS, MACTR_MAX_CHARS, MACTR_TIMEOUT = 40, 30000, 25
MACTR_PER_MIN, MACTR_PER_DAY = 12, 400      # 분석 1번 = 호출 2번(10개씩) · 하루 분석 약 150번
MACTR_MU = threading.BoundedSemaphore(2)   # 동시에 둘까지(10개씩 둘)
MACTR_LOG = []                              # 최근 호출 시각
MACTR_FAILS = []                            # 비밀값 틀린 시각(맥 전체)


TRLOG_FILE = os.path.join(HERE, "logs", "translate_log.jsonl")   # 맥 번역 기록(2026-12-08 · 총괄 건강 검진이 읽음)
TRLOG_MU = threading.Lock()


def trlog(src, ok, why="", sec=0.0, n=0, tr=""):
    """번역 한 번의 결과를 한 줄로. 시각 · 성공/실패 까닭 · 걸린 초 · 줄 수 · 번역기만(비밀값 · 댓글 원문은 넣지 않음).
    7일치만 남기고, 오늘 실패가 5번을 넘으면 파일 맨 위에 경고 한 줄."""
    if not EXT_ONLY: return
    try:
        e = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "src": str(src)[:12], "ok": bool(ok), "why": re.sub(r"[^\w .:-]", "", str(why or ""))[:40],
             "sec": round(float(sec or 0), 1), "n": max(0, min(int(n or 0), 9999)), "tr": re.sub(r"[^\w+.-]", "", str(tr or ""))[:40]}
        with TRLOG_MU:
            os.makedirs(os.path.dirname(TRLOG_FILE), exist_ok=True)
            rows = []
            if os.path.isfile(TRLOG_FILE):
                for ln in open(TRLOG_FILE, encoding="utf-8"):
                    try: x = json.loads(ln)
                    except Exception: continue
                    if isinstance(x, dict) and "t" in x: rows.append(x)
            cut = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7 * 86400))
            rows = [x for x in rows if str(x.get("t")) >= cut][-5000:] + [e]
            today = time.strftime("%Y-%m-%d")
            fails = sum(1 for x in rows if str(x.get("t", "")).startswith(today) and not x.get("ok"))
            with open(TRLOG_FILE + ".tmp", "w", encoding="utf-8") as f:
                if fails > 5:
                    f.write(json.dumps({"warning": f"⚠️ 오늘({today}) 번역 실패 {fails}번 · 맥 Claude 번역 길을 확인해 주세요"}, ensure_ascii=False) + "\n")
                for x in rows: f.write(json.dumps(x, ensure_ascii=False) + "\n")
            os.replace(TRLOG_FILE + ".tmp", TRLOG_FILE)
    except Exception:
        pass


def mac_trlog_serve(secret_hdr, body):
    """맥 쪽: Render 가 알려 준 번역 결과(어느 번역기 · 줄 수 · 초 · 까닭)를 기록에 더해요. 같은 기계 비밀값."""
    want = mac_secret()
    if not want or not hmac.compare_digest((secret_hdr or "").encode("utf-8"), want.encode("utf-8")):
        MACTR_FAILS.append(time.time()); time.sleep(1); return 401, {"error": "bad secret"}
    try: d = json.loads(body)
    except Exception: return 400, {"error": "bad request"}
    if not isinstance(d, dict): return 400, {"error": "bad request"}
    tr = str(d.get("tr") or "")
    trlog("render", "claude" in tr, d.get("why") or ("" if "claude" in tr else "fallback"), d.get("sec"), d.get("n"), tr)
    return 200, {"ok": True}


def mac_trlog_send(tr, n, sec, why=""):
    """Render 쪽: 번역이 끝나면 결과를 맥 기록으로 보내요(기다리지 않음 · 실패해도 무시)."""
    if EXT_ONLY or not mac_wanted(): return
    def go():
        try:
            b = json.dumps({"tr": str(tr or "")[:40], "n": int(n), "sec": round(float(sec), 1), "why": str(why or "")[:40]}).encode("utf-8")
            urllib.request.urlopen(urllib.request.Request(EXT_MAC + "/api/ext/trlog", data=b, method="POST",
                headers={"X-Mac-Secret": mac_secret(), "content-type": "application/json", "User-Agent": "comment-analyzer/1.0"}), timeout=5).read()
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def mac_translate_serve(secret_hdr, body):
    """맥 쪽: Render 가 보낸 번역 요청을 claude -p(sonnet)로 · 결과는 번역 기록에 한 줄."""
    t0 = time.time()
    code, r = _mac_translate_serve(secret_hdr, body)
    n = len(r.get("out") or []) if code == 200 else 0
    if code == 401 or r.get("error") == "locked": return code, r   # 비밀값 틀린 호출은 기록하지 않음(밖에서 가짜 경고 못 만들게)
    trlog("mac", code == 200, "" if code == 200 else f"{code} {r.get('error', '')}", time.time() - t0, n, "claude-mac")
    return code, r


def _mac_translate_serve(secret_hdr, body):
    """맥 쪽: Render 가 보낸 번역 요청을 claude -p(sonnet)로. 번역 말고 다른 일에는 쓰지 않아요."""
    now = time.time()
    MACTR_FAILS[:] = [t for t in MACTR_FAILS if now - t < 600]
    if len(MACTR_FAILS) >= 20: return 429, {"error": "locked"}
    want = mac_secret()
    if not want or not hmac.compare_digest((secret_hdr or "").encode("utf-8"), want.encode("utf-8")):
        MACTR_FAILS.append(now); time.sleep(1); return 401, {"error": "bad secret"}
    try:
        d = json.loads(body)
        items = [{"i": int(x["i"]), "t": str(x["t"])[:1500]} for x in d.get("items") or []]
        title = str(d.get("title") or "")[:200]
    except Exception:
        return 400, {"error": "bad request"}
    if not items or len(items) > MACTR_MAX_ITEMS or sum(len(x["t"]) for x in items) > MACTR_MAX_CHARS:
        return 400, {"error": "too big"}
    cli = find_claude_cli()
    if not cli: return 503, {"error": "no claude"}
    if not MACTR_MU.acquire(timeout=30): return 429, {"error": "busy"}
    try:
        now = time.time()
        MACTR_LOG[:] = [t for t in MACTR_LOG if now - t < 86400]
        if len(MACTR_LOG) >= MACTR_PER_DAY: return 429, {"error": "limit_day"}
        for _ in range(25):                     # 분 상한: 거절하지 않고 자리가 날 때까지 최대 25초 기다려요
            if sum(1 for t in MACTR_LOG if time.time() - t < 60) < MACTR_PER_MIN: break
            time.sleep(1)
        else:
            return 429, {"error": "busy"}
        MACTR_LOG.append(time.time())
        got = cli_translate(cli, items, title, timeout=MACTR_TIMEOUT)
    except Exception as e:
        return 502, {"error": type(e).__name__}
    finally:
        MACTR_MU.release()
    ok = {x["i"] for x in items}
    return 200, {"out": [{"i": i, "ko": (v[0] or "")[:3000] if v[0] else None, "lang": v[1]} for i, v in got.items() if i in ok]}


def translate_all(J, top, title="", paid=True):
    from concurrent.futures import ThreadPoolExecutor
    J["msg"] = "한국어 번역 중"
    key = anthropic_key() if paid else ""      # 움짤 TOP 의 추가 번역은 유료 키를 쓰지 않음(무료 범위만)
    gkey = "" if key else gemini_key()
    J["translator"] = "google"
    top_fallback = top
    rkey = groq_key()
    cli = None if (key or gkey or rkey or os.environ.get("NO_CLAUDE_CLI")) else find_claude_cli()
    idx = [n for n, c in enumerate(top) if c.get("text", "").strip()]
    res, used = {}, []
    TR_T0 = time.time()

    def run_backend(name, fn, todo, size, workers):
        chunks = [todo[a:a + size] for a in range(0, len(todo), size)]
        def run(ch):
            items = [{"i": n, "t": top[n]["text"][:1500]} for n in ch]
            for _ in range(2):
                try:
                    return fn(items)
                except Exception as e:
                    J["tr_err"] = f"{type(e).__name__}: {e}"
                    if "Not logged in" in str(e) or "HTTP" in str(e): return {}
                    time.sleep(2)
            return {}
        with ThreadPoolExecutor(workers) as ex:
            got = {}
            for p_ in ex.map(run, chunks): got.update(p_)
        if got:
            res.update(got); used.append(name)

    try:
        if key:
            run_backend("claude", lambda it: claude_translate(key, it, title), idx, 10, 4)
        mac_want = not key and paid and mac_wanted()
        if mac_want and mac_tr_ready():   # 주 번역기 = 맥 Claude(sonnet · 사용자 결정 12/8 · 밈 · 은어가 더 정확) · 10개씩 2개 동시
            run_backend("claude-mac", lambda it: mac_translate(it, title), idx, 10, 2)
        if mac_want and [n for n in idx if n not in res]:
            J["tr_note"] = MAC_TR.get("why") or "mac_off"   # 화면에 '임시 번역' 까닭 · 맥이 돌아오면 Claude 로 다시 번역
        if gkey and not key and not gemini_full_today() and [n for n in idx if n not in res]:
            run_backend("gemini", lambda it: gemini_translate(gkey, it, title), idx, 10 if paid else 20, 4 if paid else 1)   # 움짤 TOP 추가분은 한 번에(무료 한도 보호)
        left = [n for n in idx if n not in res]
        left = [n for n in idx if n not in res]
        if rkey and left:
            run_backend("groq", lambda it: groq_translate(rkey, it, title), left, 30, 2)
        left = [n for n in idx if n not in res]
        if cli and left and not (key or gkey or rkey):
            run_backend("claude-cli", lambda it: cli_translate(cli, it, title), left, 60, 2)
    except Exception as e:
        J["tr_err"] = f"{type(e).__name__}: {e}"
    if paid and idx:
        mac_trlog_send(J.get("translator") if not res else "+".join(used) + ("" if all(n in res for n in idx) else "+google"),
                       len(idx), time.time() - TR_T0, J.get("tr_note") or "")
    if res:
        for n, c in enumerate(top):
            v = res.get(n)
            ko, lg = v if isinstance(v, tuple) else (v, None)
            c["ko"] = ko
            if lg: c["lang"] = lg
        missing = [top[n] for n in idx if n not in res]
        J["translator"] = "+".join(used)
        if not missing:
            J.pop("tr_err", None)
            return
        J["translator"] += "+google"
        top_fallback = missing
    def one(c):
        r = to_korean(c.get("text", ""))
        if r:
            out, src = r
            c["src"] = src
            c["lang"] = c.get("lang") or src
            c["ko"] = out if src != "ko" and out.strip() != c["text"].strip() else None
        else:
            c["ko"] = None; c["src"] = None
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, top_fallback))


def finish_job(J, platform, vid, page_url, info, got, extra=None):
    total = info.get("comments") or 0
    T = {"collect": round(time.time() - J.get("t_start", time.time()), 1)}
    t1 = time.time()
    allc = sorted(got.values(), key=lambda x: x["likes"], reverse=True)
    k = TOP_N
    k = min(k, len(allc))
    top = allc[:k]
    # 이미지 · 움짤 댓글만 모은 댓글 전체에서 따로 좋아요순 상위(2026-12-08 · TOP 20 규칙은 그대로)
    mtop = [c for c in allc if c.get("imgs") or c.get("sticker") or c.get("stickerAnim")][:MEDIA_N]
    in_top = {id(c) for c in top}
    mextra = [c for c in mtop if id(c) not in in_top]
    # 원문 먼저 보여 주기(2026-12-08 · 속도): 번역 · 이미지 전에 TOP 20 원문과 좋아요를 화면에 먼저 보내요
    hide = ("imgs", "sticker", "stickerAnim", "gif")
    pt = []
    for i, c in enumerate(top, 1):
        c["rank"] = i
        pt.append({k2: v for k2, v in c.items() if k2 not in hide})
    J["partial"] = {"platform": platform, "vid": vid, "url": page_url, "info": info, "collected": len(allc), "k": k,
                    "top": pt, "media_top": [], "partial": True, "at": int(time.time()),
                    **{k2: (extra or {}).get(k2) for k2 in ("mode", "early", "warnings") if (extra or {}).get(k2) is not None}}
    # 번역과 이미지 저장을 함께 돌려요(2026-12-08 · 속도). 둘은 서로 다른 칸만 바꿔요.
    from concurrent.futures import ThreadPoolExecutor
    folder = os.path.join(DATA, vid, "images")

    def grab(c, tag):
        media = []
        for n, u in enumerate(c.get("imgs") or []):
            f = save_media(u, folder, f"{tag}_{n}")
            if f: media.append({"kind": "gif" if (c.get("gif") or is_anim(os.path.join(folder, f))) else "image", "file": f})
        if not c.get("imgs") and (c.get("stickerAnim") or c.get("sticker")):
            f = save_media(c.get("stickerAnim") or c.get("sticker"), folder, f"{tag}_s")
            if f: media.append({"kind": "gif", "file": f})
        c["media"] = media

    jobs = []
    for i, c in enumerate(top, 1):
        c["rank"] = i
        jobs.append((c, f"rank{i:03d}"))
    for j, c in enumerate(mextra, 1):
        jobs.append((c, f"media{j:03d}"))

    def media_all():
        t0 = time.time()
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda a: grab(*a), jobs))
        return round(time.time() - t0, 1)

    def tr_extra():
        if mextra:
            translate_all({}, mextra, info.get("desc", ""), paid=False)   # 따로 기록(J 의 번역기 표시는 TOP 20 기준)

    J["msg"] = "한국어 번역 · 이미지 저장 중"
    ex = ThreadPoolExecutor(3)                 # with 를 쓰지 않아요(끝날 때 추가 번역을 기다리지 않게)
    if True:
        fm = ex.submit(media_all)
        fx = ex.submit(tr_extra)
        translate_all(J, top, info.get("desc", ""))
        T["translate"] = round(time.time() - t1, 1)
        J["msg"] = "이미지 저장 · 마무리 중"
        T["media"] = fm.result()
        try:
            fx.result(timeout=max(1.0, 20 - (time.time() - t1)))   # 움짤 TOP 추가 번역은 최대 20초만 기다려요
        except Exception:
            pass
        ex.shutdown(wait=False, cancel_futures=True)
    for c in top + mextra:
        c.pop("imgs", None); c.pop("sticker", None); c.pop("stickerAnim", None); c.pop("gif", None)
    T["after_collect"] = round(time.time() - t1, 1)
    media_top = []
    for j, c in enumerate(mtop, 1):
        if c.get("media"):
            d = dict(c); d["mrank"] = j; media_top.append(d)
    res = {"platform": platform, "vid": vid, "url": page_url, "info": info, "collected": len(allc), "k": k,
           "rule": f"좋아요 상위 {TOP_N}개", "top": top, "media_top": media_top, "timing": T, "at": int(time.time()), "translator": J.get("translator"), "tr_err": J.get("tr_err"), "tr_note": J.get("tr_note")}
    if extra: res.update(extra)
    os.makedirs(os.path.join(DATA, vid), exist_ok=True)
    with open(os.path.join(DATA, vid, "result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    J.update(state="done", msg="완료", result=res)


YT_KEY_FILE = os.path.join(HERE, "youtube_key.txt")


def youtube_key():
    k = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not k and os.path.exists(YT_KEY_FILE):
        k = open(YT_KEY_FILE, encoding="utf-8").read().strip()
    return k


def youtube_id(url):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})", url)
    return m.group(1) if m else None


class YTApiError(RuntimeError):
    def __init__(self, reason, msg):
        super().__init__(msg); self.reason = reason


def yt_api(path, params, key):
    q = urllib.parse.urlencode({**params, "key": key})
    req = urllib.request.Request(f"https://www.googleapis.com/youtube/v3/{path}?{q}", headers={"User-Agent": "comment-analyzer/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8")).get("error", {})
            reason = (err.get("errors") or [{}])[0].get("reason", "") or str(e.code)
            msg = err.get("message", "")
        except Exception:
            reason, msg = str(e.code), ""
        raise YTApiError(reason, f"YouTube API {e.code} {reason}: {msg[:120]}")


def iso_seconds(d):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m: return None
    dd, h, mi, se = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + se


def run_youtube_api(J, vid, key):
    """YouTube Data API(무료 키)로 영상 정보와 댓글 수집. 사용량: 정보 1 + 댓글 100개당 1."""
    J.update(state="running", msg="영상 정보 확인 중 (YouTube API)", vid=vid)
    it = (yt_api("videos", {"part": "snippet,statistics,contentDetails", "id": vid}, key).get("items") or [None])[0]
    if not it:
        raise RuntimeError("유튜브 영상을 찾을 수 없습니다(비공개·삭제·주소 오류일 수 있음).")
    sn, st = it.get("snippet", {}), it.get("statistics", {})
    total = int(st.get("commentCount") or 0)
    info = {"author": sn.get("channelTitle"), "desc": (sn.get("title") or "")[:200],
            "duration": iso_seconds(it.get("contentDetails", {}).get("duration")),
            "plays": int(st.get("viewCount") or 0), "likes": int(st.get("likeCount") or 0), "comments": total}
    fast = J.get("mode") != "full"
    pages = 6 if fast else 50                     # 빠른 600개 / 정밀 5,000개 (인기순 앞쪽)
    J.update(total=total, msg="댓글 수집 중 (YouTube API)")
    got, token = {}, None
    for _ in range(pages):
        params = {"part": "snippet", "videoId": vid, "order": "relevance", "maxResults": 100, "textFormat": "plainText"}
        if token: params["pageToken"] = token
        try:
            d = yt_api("commentThreads", params, key)
        except YTApiError as e:
            if e.reason == "commentsDisabled":
                raise RuntimeError("이 영상은 작성자가 댓글을 꺼 두어 수집할 댓글이 없습니다. 다른 영상 주소를 넣어 주세요.")
            if got:                               # 중간에 막히면 모은 것까지만 사용
                J.setdefault("warnings", []).append(f"YouTube API가 중간에 막혀({e.reason}) {len(got):,}개까지만 확인했습니다.")
                break
            raise
        for t in d.get("items") or []:
            c = t["snippet"]["topLevelComment"]["snippet"]
            got[t["id"]] = {"cid": t["id"], "likes": c.get("likeCount") or 0, "replies": t["snippet"].get("totalReplyCount") or 0,
                            "time": c.get("publishedAt"), "type": 1, "text": c.get("textOriginal") or c.get("textDisplay") or "",
                            "lang": None, "imgs": yt_img(c), "sticker": None, "stickerAnim": None,
                            "user": (c.get("authorDisplayName") or "").lstrip("@")}
        J["collected"] = len(got)
        token = d.get("nextPageToken")
        if not token: break
    if not got:
        raise RuntimeError("가져올 수 있는 댓글이 없습니다(댓글 비활성 영상일 수 있음).")
    note = (f"유튜브 인기순 앞쪽 {len(got):,}개(전체 {total:,}개) 중에서 좋아요 상위를 골랐습니다.")
    finish_job(J, "youtube", vid, f"https://www.youtube.com/watch?v={vid}", info, got,
               {"mode": "fast" if fast else "full", "early": False, "note": note, "source": "api", "warnings": J.get("warnings") or [],
                "coverage": round(len(got) / total, 3) if total else None})


def yt_img(c):
    """YouTube 댓글에 붙은 그림 · 움짤(snippet.imageUrl · 2026-11 전체 공개 · 서명 링크 6시간 만료라 분석 때 바로 저장)."""
    u = c.get("imageUrl")
    return [u] if isinstance(u, str) and u.startswith("https://") else []


def run_youtube(J, url):
    vid, key = youtube_id(url), youtube_key()
    if vid and key:
        try:
            return run_youtube_api(J, vid, key)
        except YTApiError as e:
            J["api_err"] = str(e)                 # 한도 초과·키 오류 등: 아래 yt-dlp로 계속
            J["collected"] = 0
    return run_youtube_ytdlp(J, url)


def run_youtube_ytdlp(J, url):
    local = os.path.join(HERE, ".venv", "bin", "yt-dlp")
    ytdlp = local if os.path.exists(local) else shutil.which("yt-dlp")
    if not ytdlp:
        raise RuntimeError("서버에 yt-dlp가 설치되어 있지 않습니다.")
    J.update(state="running", msg="영상 정보 확인 중")
    if not url.lower().startswith("https://"):
        url = "https://" + url.split("://", 1)[-1]
    r = subprocess.run([ytdlp, "--skip-download", "--no-warnings", "--no-playlist", "--ignore-no-formats-error", "-J", "--", url],
                       capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError("유튜브 영상 정보를 가져오지 못했습니다(yt-dlp가 오래되었을 수 있음: pip install -U yt-dlp): " + (r.stderr.strip().splitlines() or ["알 수 없는 오류"])[-1][:200])
    d = json.loads(r.stdout)
    vid = d["id"]
    total = int(d.get("comment_count") or 0)
    info = {"author": d.get("uploader") or d.get("channel"), "desc": (d.get("title") or "")[:200],
            "duration": d.get("duration"), "plays": int(d.get("view_count") or 0),
            "likes": int(d.get("like_count") or 0), "comments": total}
    if d.get("comment_count") is None and d.get("availability") is None:
        pass
    k_target = max(MIN_K, min(MAX_K, round(total * RATIO))) if total else MIN_K
    fast = J.get("mode") != "full"
    n = max(600, k_target * 4) if fast else 5000
    J.update(vid=vid, total=total, msg=f"댓글 수집 중 (유튜브 인기순 상위 {n}개, 1~2분 걸릴 수 있음)")
    r = subprocess.run([ytdlp, "--skip-download", "--no-warnings", "--no-playlist", "--ignore-no-formats-error", "--write-comments", "-J",
                        "--extractor-args", f"youtube:comment_sort=top;max_comments={n},{n},0,0,1", "--", url],
                       capture_output=True, text=True, timeout=1500)
    if r.returncode != 0:
        raise RuntimeError("유튜브 댓글을 가져오지 못했습니다: " + (r.stderr.strip().splitlines() or ["알 수 없는 오류"])[-1][:200])
    if "Comments are turned off" in r.stderr:
        raise RuntimeError("이 영상은 작성자가 댓글을 꺼 두어 수집할 댓글이 없습니다. 다른 영상 주소를 넣어 주세요.")
    cs = json.loads(r.stdout).get("comments") or []
    got = {}
    for c in cs:
        if c.get("parent") not in (None, "root"): continue
        got[c["id"]] = {"cid": c["id"], "likes": c.get("like_count") or 0, "replies": 0, "time": c.get("timestamp"),
                        "type": 1, "text": c.get("text", ""), "lang": None, "imgs": [], "sticker": None,
                        "stickerAnim": None, "user": (c.get("author") or "").lstrip("@")}
    J["collected"] = len(got)
    if not got:
        raise RuntimeError("가져올 수 있는 댓글이 없습니다(댓글 비활성 영상일 수 있음).")
    note = (f"유튜브가 인기순으로 내려주는 댓글 앞쪽 {len(got):,}개 중에서 좋아요 상위를 골랐습니다. 전체 {total:,}개를 모두 본 것은 아니며, "
            "유튜브의 인기순은 좋아요 순과 약간 다를 수 있어 일부 누락 가능성이 있습니다." if fast else
            f"유튜브가 내려주는 댓글 {len(got):,}개 중에서 상위를 골랐습니다.")
    finish_job(J, "youtube", vid, f"https://www.youtube.com/watch?v={vid}", info, got,
               {"mode": "fast" if fast else "full", "early": False, "note": note, "source": "yt-dlp", "api_err": J.get("api_err")})


CACHE_HOURS = float(os.environ.get("CACHE_HOURS", "6"))


def cached_result(vid, mode):
    """같은 영상을 CACHE_HOURS 안에 다시 요청하면 저장된 결과를 돌려줌. 정밀 결과는 빠른 요청에도 씀."""
    p = os.path.join(DATA, str(vid), "result.json")
    try:
        if time.time() - os.path.getmtime(p) > CACHE_HOURS * 3600: return None
        r = json.load(open(p, encoding="utf-8"))
    except Exception:
        return None
    if mode == "full" and r.get("mode") != "full": return None
    if r.get("rule") != f"좋아요 상위 {TOP_N}개": return None
    r["cached"] = True
    return r


def use_cache(J, vid):
    if J.get("force"): return False
    r = cached_result(vid, J.get("mode"))
    if not r: return False
    if not str(r.get("url", "")).startswith("https://"):   # 예전에 저장된 이상한 원본 주소 정리
        r["url"] = (f"https://www.youtube.com/watch?v={vid}" if r.get("platform") == "youtube"
                    else f"https://www.tiktok.com/@_/video/{vid}")
    if needs_mac_retr(r):
        J.update(state="running", msg="Claude 로 다시 번역 중", vid=vid)
        retranslate_result(r, vid)
    J.update(state="done", msg="저장된 결과", vid=vid, result=r, collected=r.get("collected", 0), total=(r.get("info") or {}).get("comments", 0))
    return True


def needs_mac_retr(r):
    """임시 번역(Gemini · Groq · Google)된 결과인가 + 지금 맥 Claude 를 쓸 수 있나."""
    t = str((r or {}).get("translator") or "")
    return bool(t) and "claude" not in t and mac_wanted() and time.time() >= MAC_TR["down_until"] and mac_alive()


def mac_retranslate_items(items, title):
    """[{i, t}] → {i: (ko, lang)} · 맥 Claude 만(다른 번역기로 내려가지 않음) · 10개씩 2개 동시."""
    from concurrent.futures import ThreadPoolExecutor
    chunks = [items[a:a + 10] for a in range(0, len(items), 10)]
    got = {}
    with ThreadPoolExecutor(2) as ex:
        for g in ex.map(lambda ch: mac_translate(ch, title), chunks): got.update(g)
    return got


RETR_MU = threading.Lock()
RETR_LOG = []


def retranslate_result(r, vid=None):
    """저장 결과의 TOP 20 + 그림 댓글을 맥 Claude 로 다시 번역해 r 을 고치고, 파일이 있으면 같이 바꿔요."""
    try:
        cs = list(r.get("top") or []) + [c for c in (r.get("media_top") or []) if not c.get("rank")]
        items = [{"i": n, "t": str(c.get("text") or "")[:1500]} for n, c in enumerate(cs) if str(c.get("text") or "").strip()][:40]
        if not items: return False
        with RETR_MU:
            got = mac_retranslate_items(items, (r.get("info") or {}).get("desc", ""))
        if len(got) < len(items) * 0.8: return False
        for n, c in enumerate(cs):
            v = got.get(n)
            if not v: continue
            ko, lg = v
            c["ko"] = ko if ko and ko.strip() != str(c.get("text") or "").strip() else None
            if lg: c["lang"] = lg
        byrank = {c.get("rank"): c for c in r.get("top") or []}
        for c in r.get("media_top") or []:          # TOP 20 안의 그림 댓글은 같은 번역으로
            t = byrank.get(c.get("rank"))
            if t: c["ko"], c["lang"] = t.get("ko"), t.get("lang") or c.get("lang")
        r["translator"], r["tr_note"], r["tr_retr_at"] = "claude-mac", None, int(time.time())
        if vid and re.fullmatch(r"[\w-]{1,80}", str(vid)):
            p = os.path.join(DATA, str(vid), "result.json")
            if os.path.isfile(p):
                keep = {k: v for k, v in r.items() if k != "cached"}
                with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(keep, f, ensure_ascii=False)
                os.replace(p + ".tmp", p)
        return True
    except Exception as e:
        r["tr_err"] = f"다시 번역 실패: {type(e).__name__}"[:120]
        return False


# ---------------- 비서가 읽어 오는 플랫폼(2026-12-08 · 인스타그램 · 도우인 · X · 빌리빌리) ----------------
# 서버가 이 플랫폼을 직접 부르지 않아요. 요청만 맥에 적고, 비서가 앱 내장 브라우저(로그인된 계정)로 읽어
# ext_req.py submit 으로 넣으면 기존 흐름(번역 · 그림 저장 · 움짤 TOP)으로 결과를 만들어요.
EXT_ONLY = os.environ.get("EXT_ONLY") == "1"           # 맥: 요청 · 결과만 받는 서버(Funnel :10000)
EXT_MAC = os.environ.get("EXT_MAC_URL", "https://macbook-pro.tail7096fd.ts.net:10000").rstrip("/")
EXT_DIR = os.path.join(HERE, "ext_requests")
EXT_MAX_PENDING, EXT_MAX_DAY = 20, 40
EXT_NAME = {"instagram": "인스타그램", "douyin": "도우인", "x": "X", "bilibili": "빌리빌리"}
EXT_MU = threading.Lock()


def ext_canon(url):
    """비서 읽기 플랫폼 주소면 (플랫폼, 고유 키, 새로 만든 주소). 아니면 None. 입력값을 그대로 쓰지 않아요."""
    u = (url or "").strip()
    if not is_web_url(u): return None
    full = u if "://" in u else "https://" + u
    if host_is(full, "instagram.com"):
        m = re.search(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,40})", full)
        if m: return "instagram", "ig_" + m.group(1), f"https://www.instagram.com/p/{m.group(1)}/"
    elif host_is(full, "douyin.com", "iesdouyin.com"):
        m = re.search(r"(?:/(?:video|note)/|modal_id=)(\d{8,25})", full)
        if m: return "douyin", "dy_" + m.group(1), f"https://www.douyin.com/video/{m.group(1)}"
        m = re.match(r"https?://v\.douyin\.com/([A-Za-z0-9_-]{4,20})/?$", full)
        if m: return "douyin", "dys_" + m.group(1), f"https://v.douyin.com/{m.group(1)}/"
    elif host_is(full, "x.com", "twitter.com"):
        m = re.search(r"(?:x|twitter)\.com/(\w{1,15})/status/(\d{5,25})", full)
        if m: return "x", "x_" + m.group(2), f"https://x.com/{m.group(1)}/status/{m.group(2)}"
    elif host_is(full, "bilibili.com", "b23.tv"):
        m = re.search(r"bilibili\.com/(?:[\w-]{1,12}/)?video/(BV[0-9A-Za-z]{10}|av\d{1,15})", full)
        if m: return "bilibili", "bl_" + m.group(1), f"https://www.bilibili.com/video/{m.group(1)}/"
        m = re.match(r"https?://b23\.tv/([A-Za-z0-9]{4,20})/?$", full)
        if m: return "bilibili", "bls_" + m.group(1), f"https://b23.tv/{m.group(1)}"
    return None


def ext_is_platform(url):
    full = (url or "").strip()
    full = full if "://" in full else "https://" + full
    return host_is(full, "instagram.com", "douyin.com", "iesdouyin.com", "x.com", "twitter.com", "bilibili.com", "b23.tv")


def ext_path(rid):
    return os.path.join(EXT_DIR, rid + ".json") if re.fullmatch(r"[0-9a-f]{12}", rid or "") else None


def ext_load(rid):
    p = ext_path(rid)
    if not p or not os.path.isfile(p): return None
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except Exception:
        return None


def ext_save(r):
    os.makedirs(EXT_DIR, exist_ok=True)
    p = ext_path(r["rid"]); tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(r, f, ensure_ascii=False)
    os.replace(tmp, p)


def ext_all():
    out = []
    if os.path.isdir(EXT_DIR):
        for n in os.listdir(EXT_DIR):
            if n.endswith(".json"):
                r = ext_load(n[:-5])
                if r: out.append(r)
    return sorted(out, key=lambda r: r.get("at", 0))


def ext_public(r):
    return {k: r.get(k) for k in ("rid", "platform", "url", "state", "msg", "at", "done_at")}


def ext_request(url, force=False):
    """요청 접수(맥). 같은 글이 기다리는 중이면 그 요청을, 7일 안에 끝난 결과가 있으면 그 결과를 돌려줘요."""
    c = ext_canon(url)
    if not c:
        return 400, {"error": "bad url", "msg": "글 주소를 알아보지 못했어요. 인스타그램 게시물 · 도우인 영상 · X 포스트 · 빌리빌리 영상 주소를 넣어 주세요."}
    plat, key, canon = c
    now = time.time()
    with EXT_MU:
        allr = ext_all()
        for r in reversed(allr):
            if r.get("key") != key: continue
            if r.get("state") in ("pending", "reading"): return 200, ext_public(r)
            if r.get("state") == "done" and not force and now - r.get("done_at", 0) < 7 * 86400: return 200, ext_public(r)
            break
        if sum(1 for r in allr if r.get("state") in ("pending", "reading")) >= EXT_MAX_PENDING:
            return 429, {"error": "busy", "msg": "기다리는 요청이 많아요. 앞 요청이 끝난 뒤 다시 넣어 주세요."}
        if sum(1 for r in allr if now - r.get("at", 0) < 86400) >= EXT_MAX_DAY:
            return 429, {"error": "busy", "msg": "오늘 받을 수 있는 요청 수를 다 썼어요. 내일 다시 넣어 주세요."}
        r = {"rid": secrets.token_hex(6), "platform": plat, "key": key, "url": canon, "state": "pending", "at": int(now),
             "msg": f"비서가 {EXT_NAME[plat]}에서 읽어 올게요(보통 몇 분 ~ 몇 시간 · 맥이 켜져 있어야 해요)"}
        ext_save(r)
    return 200, ext_public(r)


def _num(v):
    """좋아요 수: 숫자 또는 '6.1万' · '1.5천' · '1.2K' 같은 글자."""
    if isinstance(v, bool): return 0
    if isinstance(v, (int, float)): return max(0, int(v))
    t = str(v or "").strip().replace(",", "").replace(" ", "")
    m = re.match(r"^([\d.]+)(万|萬|億|亿|천|만|억|[KkMm])?", t)
    if not m: return 0
    try: n = float(m.group(1))
    except ValueError: return 0
    mul = {"万": 1e4, "萬": 1e4, "만": 1e4, "亿": 1e8, "億": 1e8, "억": 1e8, "천": 1e3, "K": 1e3, "k": 1e3, "M": 1e6, "m": 1e6}.get(m.group(2) or "", 1)
    return int(n * mul)


def ext_ingest(rid, data):
    """비서가 읽어 온 파일(data)을 기존 결과 흐름에 넣어요(번역 · 그림 저장 · 움짤 TOP)."""
    r = ext_load(rid)
    if not r: raise RuntimeError("없는 요청 번호예요.")
    got, info, warn = ext_build(data)
    r.update(state="reading", msg="번역 · 그림 저장 중"); ext_save(r)
    J = {"t_start": time.time(), "mode": "assist"}
    finish_job(J, r["platform"], "ext-" + rid, r["url"], info, got,
               {"mode": "assist", "source": "assistant", "seen": data.get("seen"), "warnings": warn, "rid": rid})
    r.update(state="done", msg="완료", done_at=int(time.time())); ext_save(r)
    return J["result"]


def ext_build(data):
    """읽어 온 댓글(비서 파일 · 북마클릿) → (got, info, warnings). 글자 길이 · 그림 주소(허용 호스트)를 걸러요."""
    cs = data.get("comments") if isinstance(data, dict) else None
    if not isinstance(cs, list) or not cs: raise RuntimeError("comments 가 비어 있어요.")
    got = {}
    for n, c in enumerate(cs[:300]):
        if not isinstance(c, dict): continue
        text = str(c.get("text") or "")[:3000]
        imgs = [u for u in (c.get("imgs") or []) if isinstance(u, str) and media_ok(u)][:4]
        if not text.strip() and not imgs: continue
        t = c.get("time")
        got[f"c{n}"] = {"cid": f"c{n}", "likes": _num(c.get("likes")), "replies": _num(c.get("replies")),
                        "time": t if isinstance(t, (int, float)) or (isinstance(t, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}[T\d:.+\-Z]*", t)) else None,
                        "text": text, "user": str(c.get("user") or "")[:80], "imgs": imgs,
                        "sticker": None, "stickerAnim": None, "gif": bool(c.get("gif"))}
    if not got: raise RuntimeError("읽을 댓글이 없어요.")
    inf = data.get("info") if isinstance(data.get("info"), dict) else {}
    info = {"author": str(inf.get("author") or "")[:80] or None, "desc": str(inf.get("desc") or "")[:200],
            "plays": _num(inf.get("plays")), "likes": _num(inf.get("likes")), "comments": _num(inf.get("comments"))}
    warn = [str(w)[:300] for w in (data.get("warnings") or [])[:5] if w and isinstance(w, str)]
    return got, info, warn


def run_import(jid, data, plat, key, canon):
    """북마클릿(사용자 브라우저가 화면에서 읽어 보낸 댓글) → 기존 결과 흐름. 서버는 그 플랫폼을 부르지 않아요."""
    J = JOBS[jid]
    J["t_start"] = time.time()
    try:
        got, info, warn = ext_build(data)
        J.update(state="running", msg="한국어 번역 · 이미지 저장 중", collected=len(got), total=info.get("comments") or 0)
        seen = len(got)
        finish_job(J, plat, "bm-" + hashlib.sha1(key.encode()).hexdigest()[:12], canon, info, got,
                   {"mode": "bookmarklet", "source": "bookmarklet", "seen": seen, "warnings": warn})
    except Exception as e:
        J.update(state="error", msg=f"가져온 댓글을 처리하지 못했어요: {e}"[:300])


def ext_fail(rid, why):
    r = ext_load(rid)
    if not r: raise RuntimeError("없는 요청 번호예요.")
    r.update(state="failed", msg=str(why or "비서가 읽지 못했어요.")[:300], done_at=int(time.time()))
    ext_save(r)


def mac_shared_password():
    """맥 키체인의 공통 비밀번호(계정 추적 · 다운로더와 같은 항목)."""
    try:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", "keyword-rank", "-s", "trend-keyword-rank", "-w"],
                           capture_output=True, text=True, timeout=15)
        v = r.stdout.strip("\r\n")
        if r.returncode != 0 or not v: return ""
        if re.fullmatch(r"[0-9a-fA-F]{16,}", v) and len(v) % 2 == 0:
            try: v = bytes.fromhex(v).decode("utf-8")
            except (ValueError, UnicodeDecodeError): pass
        return v
    except Exception:
        return ""


def mac_call(method, path, key, body=None):
    """Render → 맥(비서 읽기 서버). 사용자 비밀번호 머리글을 그대로 넘겨요(맥도 다시 확인)."""
    req = urllib.request.Request(EXT_MAC + path, data=body, method=method,
                                 headers={"X-Key": key or "", "content-type": "application/json", "User-Agent": "comment-analyzer/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read(), r.headers.get("content-type", "application/json")
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:20000], e.headers.get("content-type", "application/json")
    except Exception:
        return 503, json.dumps({"error": "mac offline", "msg": "요청을 받는 맥이 꺼져 있거나 잠들어 있어요. 맥이 켜진 뒤 다시 넣어 주세요."}, ensure_ascii=False).encode("utf-8"), "application/json"


def run_job(job_id, url):
    J = JOBS[job_id]
    J["t_start"] = time.time()
    try:
        if not is_web_url(url):
            raise RuntimeError("TikTok 또는 YouTube 영상 주소(https://…)를 넣어 주세요.")
        if host_is(url, "youtube.com", "youtu.be"):
            v = youtube_id(url)
            if v and use_cache(J, v): return
            return run_youtube(J, url)
        if ext_is_platform(url):
            raise RuntimeError("이 플랫폼은 '비서 읽기' 요청으로 받아요. 새로고침한 뒤 다시 넣어 주세요.")
        vid, page_url = resolve_video(url)
        if use_cache(J, vid): return
        J.update(state="running", msg="영상 정보 확인 중", vid=vid)
        try:
            info = video_info(page_url)
        except Exception:
            info = {}
        total = info.get("comments") or 0
        warnings = []
        if not info:
            warnings.append("TikTok이 영상 정보를 주지 않아(보안 확인 화면 등) 전체 댓글 수를 모릅니다. 조회수·좋아요도 비어 있을 수 있어요.")
        J.update(total=total, msg="댓글 수집 중")
        got, cursor, misses, pages, errs = {}, 0, 0, 0, 0
        fast = J.get("mode") != "full"
        k_target = max(MIN_K, min(MAX_K, round(total * RATIO))) if total else MIN_K
        min_seen = int(os.environ.get("FAST_MIN_SEEN", "0"))     # 빠른 모드는 속도 우선(사용자 결정). 정확도는 정밀 모드로
        heap, last_improve, early, stop = [], 0, False, "limit"
        limit = total + 600 if total else 200000                  # 전체 수를 모르면 끝(has_more)까지
        # 4쪽씩 함께 받아요(2026-12-08 · 속도). 커서는 50씩 늘어나는 번호라 미리 정할 수 있어요.
        from concurrent.futures import ThreadPoolExecutor
        par = max(1, int(os.environ.get("TT_PAR", "4")))
        mheap, media_pages = [], int(os.environ.get("MEDIA_MAX_PAGES", "32"))   # 움짤 TOP 도 좋아지는 동안은 조금 더(최대 쪽 수)
        pool = ThreadPoolExecutor(par)

        def one_page(cur):
            try:
                return cur, fetch_page(vid, cur)
            except Exception:
                return cur, None
        try:
            while cursor < limit:
                if J.get("cancel"): stop = "cancel"; break
                curs = [cursor + 50 * n for n in range(par) if cursor + 50 * n < limit]
                batch = list(pool.map(one_page, curs))
                if all(j is None for _, j in batch):
                    misses += 1; errs += 1
                    if misses > 12: stop = "errors"; break
                    time.sleep(2); continue
                for _, j in batch:                    # 먼저 이번 묶음의 댓글을 다 담아요
                    for c in (j or {}).get("comments") or []:
                        got[c["cid"]] = parse_comment(c)
                J["collected"] = len(got)
                nxt_max = cursor
                for cur, j in batch:
                    if j is None:
                        errs += 1; continue
                    cs = j.get("comments") or []
                    pages += 1
                    if fast and cs:
                        improved = False
                        for c in cs:
                            l = c.get("digg_count", 0)
                            if len(heap) < k_target:
                                heapq.heappush(heap, l); improved = True
                            elif l > heap[0]:
                                heapq.heapreplace(heap, l); improved = True
                            if pages <= media_pages and (c.get("image_list") or c.get("sticker") or c.get("cmt_sticker_struct")):
                                if len(mheap) < MEDIA_N:
                                    heapq.heappush(mheap, l); improved = True
                                elif l > mheap[0]:
                                    heapq.heapreplace(mheap, l); improved = True
                        if improved: last_improve = pages
                        elif pages - last_improve >= PATIENCE and pages >= MIN_PAGES and len(got) >= min_seen:
                            early = True; stop = "early"; break
                    if not cs:
                        misses += 1
                        # 끝에 도달한 뒤의 빈 응답이 연속되면 종료
                        if misses >= 6 and not j.get("has_more") and cur >= total - 100: stop = "end"; break
                        if misses >= 40: stop = "empty"; break
                    else:
                        misses = 0
                    nxt = j.get("cursor") or 0
                    nxt_max = max(nxt_max, nxt if nxt > cur else cur + 50)
                if stop in ("early", "end", "empty"): break
                cursor = max(nxt_max, cursor + 50 * len(curs))
                time.sleep(0.2)
        finally:
            pool.shutdown(wait=False)
        if stop == "errors":
            warnings.append(f"TikTok에서 댓글을 가져오다 오류가 이어져 중간에 멈췄습니다({len(got):,}개만 확인). 상위 댓글이 빠졌을 수 있으니 잠시 뒤 '새로 분석'을 눌러 주세요.")
        elif stop == "empty":
            warnings.append(f"TikTok이 빈 응답만 보내 중간에 멈췄습니다({len(got):,}개만 확인). 상위 댓글이 빠졌을 수 있어요.")
        elif stop == "limit" and not total:
            warnings.append(f"전체 댓글 수를 몰라 {len(got):,}개까지만 확인했습니다.")
        if not got:
            raise RuntimeError("댓글을 하나도 가져오지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
        cov = round(len(got) / total, 3) if total else None
        finish_job(J, "tiktok", vid, page_url, info, got,
                   {"mode": "fast" if fast else "full", "early": early, "pages": pages, "stop": stop,
                    "coverage": cov, "fetch_errors": errs, "warnings": warnings})
    except Exception as e:
        J.update(state="error", msg=f"{type(e).__name__}: {e}")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def client_ip(self):
        # Render 앞단(Cloudflare)이 덮어쓰는 CF-Connecting-IP 를 믿어요(사용자가 꾸며낼 수 없음).
        # 대시보드 Cloudflare 함수를 거치면 그 값은 함수의 주소라서, 함수가 X-Forwarded-For 에 넣은
        # 사람 주소(앞단이 덧붙인 함수 주소 바로 앞 값)를 써요. 로컬에선 접속 주소.
        if EXT_ONLY: return "mac"                 # 맥(Funnel 뒤): 머리글은 꾸밀 수 있어 믿지 않고 한 묶음으로 세요
        cf = (self.headers.get("CF-Connecting-IP") or "").strip()[:64]
        if not cf: return self.client_address[0]
        if self.headers.get("CF-Worker"):
            parts = [x.strip() for x in (self.headers.get("X-Forwarded-For") or "").split(",")]
            if cf in parts:
                i = len(parts) - 1 - parts[::-1].index(cf)
                if i > 0 and parts[i - 1]: return "w:" + parts[i - 1][:64]
        return cf

    def auth_locked(self):
        with AUTH_MU:
            return AUTH_LOCKED.get(self.client_ip(), 0) > time.time()

    def auth_fail(self):
        now, ip = time.time(), self.client_ip()
        with AUTH_MU:
            lst = [t for t in AUTH_FAILS.pop(ip, []) if now - t < AUTH_WIN] + [now]
            if len(lst) >= AUTH_PER_IP: AUTH_LOCKED[ip] = now + AUTH_LOCK
            else: AUTH_FAILS[ip] = lst            # 맨 뒤로(가장 최근)
            while len(AUTH_FAILS) > AUTH_MAX_IPS: AUTH_FAILS.pop(next(iter(AUTH_FAILS)))   # 오래된 것부터 지움
            if len(AUTH_LOCKED) > AUTH_MAX_IPS:
                for k in [k for k, v in AUTH_LOCKED.items() if v <= now]: AUTH_LOCKED.pop(k)
                while len(AUTH_LOCKED) > AUTH_MAX_IPS: AUTH_LOCKED.pop(next(iter(AUTH_LOCKED)))

    def authed(self, q=None):
        if not ACCESS_KEY: return True
        k = urllib.parse.unquote(self.headers.get("X-Key") or "")
        if not k: return False
        if self.auth_locked(): return False
        if not AUTH_QUEUE.acquire(blocking=False): return False   # 줄이 꽉 차면 확인하지 않고 거절
        try:
            with AUTH_SLOW:                       # 확인 자체를 한 줄로 · 틀리면 줄을 잡은 채 1~2초 쉼
                if hmac.compare_digest(k.encode("utf-8"), ACCESS_KEY.encode("utf-8")): return True
                time.sleep(1 + secrets.randbelow(1000) / 1000)
        finally:
            AUTH_QUEUE.release()
        self.auth_fail()
        return False

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/health":                   # 잠들기 방지 모니터용(키 불필요, 가벼움)
            return self.send(200, "ok", "text/plain; charset=utf-8")
        if u.path == "/api/auth":                 # 공통 잠금: 비밀번호가 필요한지 · 맞는지
            if not ACCESS_KEY: return self.send(200, {"required": False, "ok": True})
            ok = self.authed()
            return self.send(200, {"required": True, "ok": ok, "locked": (not ok) and self.auth_locked()})
        m = re.match(r"^/img/(ext-[0-9a-f]{12})/([\w.\-]+)$", u.path)
        if m and not EXT_ONLY:                    # 비서 읽기 결과 그림: 맥에서 받아 전해요(토큰은 맥이 확인)
            t = q.get("t", [""])[0][:64]
            code, b, ct = mac_call("GET", f"/img/{m.group(1)}/{m.group(2)}?t={urllib.parse.quote(t)}", "")
            if code == 200 and ct.split(";")[0] in ("image/jpeg", "image/png", "image/gif", "image/webp"):
                return self.send(200, b, ct.split(";")[0])
            return self.send(404 if code != 401 else 401, {"error": "not found"})
        if EXT_ONLY and not (u.path.startswith("/img/ext-") or u.path.startswith("/api/ext/")):
            return self.send(404, {"error": "not found"})   # 맥 서버는 비서 읽기 요청 · 결과만
        m = re.match(r"^/img/([\w-]+)/([\w.\-]+)$", u.path)
        if m:                                     # 이미지: 비밀번호 대신 영상별 토큰(?t=)
            if ACCESS_KEY and not hmac.compare_digest((q.get("t", [""])[0]).encode("utf-8"), img_token(m.group(1)).encode("utf-8")):
                return self.send(401, {"error": "access key required"})
            p = os.path.join(DATA, m.group(1), "images", m.group(2))
            if os.path.isfile(p):
                ext = p.rsplit(".", 1)[-1]
                ct = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp", "heic": "image/heic"}.get(ext, "application/octet-stream")
                with open(p, "rb") as f: return self.send(200, f.read(), ct)
            return self.send(404, {"error": "not found"})
        if u.path != "/" and u.path != "/index.html" and not self.authed():
            return self.send(401, {"error": "access key required"})
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if u.path in ("/api/ext/status", "/api/ext/result"):
            rid = q.get("rid", [""])[0][:12]
            if not re.fullmatch(r"[0-9a-f]{12}", rid): return self.send(400, {"error": "bad id"})
            if not EXT_ONLY:
                code, b, ct = mac_call("GET", f"{u.path}?rid={rid}", self.headers.get("X-Key") or "")
                return self.send(code, b, "application/json; charset=utf-8")
            r = ext_load(rid)
            if not r: return self.send(404, {"error": "no request", "msg": "요청을 찾지 못했어요."})
            if u.path == "/api/ext/status": return self.send(200, ext_public(r))
            p = os.path.join(DATA, "ext-" + rid, "result.json")
            if r.get("state") != "done" or not os.path.isfile(p): return self.send(404, {"error": "not ready"})
            with open(p, encoding="utf-8") as f: res = json.load(f)
            res["imgt"] = img_token("ext-" + rid)
            return self.send(200, res)
        if u.path == "/api/status":
            J = JOBS.get(q.get("id", [""])[0])
            if not J: return self.send(404, {"error": "no job"})
            st = {k: J.get(k) for k in ("state", "msg", "collected", "total")}
            st["partial"] = bool(J.get("partial"))
            return self.send(200, st)
        if u.path == "/api/result":
            J = JOBS.get(q.get("id", [""])[0])
            if J and J.get("state") != "done" and q.get("partial") == ["1"] and J.get("partial"):
                return self.send(200, J["partial"])   # 원문 먼저(번역 · 이미지 없음)
            if not J or J.get("state") != "done": return self.send(404, {"error": "not ready"})
            r = dict(J["result"])
            r["imgt"] = img_token(r.get("vid") or "")
            return self.send(200, r)
        self.send(404, {"error": "not found"})

    def do_HEAD(self):
        ok = urllib.parse.urlparse(self.path).path in ("/", "/index.html", "/health")
        self.send_response(200 if ok else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        if EXT_ONLY and self.path == "/api/ext/trlog":       # Render → 맥 번역 기록(기계 비밀값)
            try: n = int(self.headers.get("Content-Length", "0"))
            except ValueError: n = -1
            if n < 0 or n > 2048: return self.send(400, {"error": "bad request"})
            if len([t for t in MACTR_FAILS if time.time() - t < 600]) >= 20: return self.send(429, {"error": "locked"})
            code, r = mac_trlog_serve(self.headers.get("X-Mac-Secret") or "", self.rfile.read(n))
            return self.send(code, r)
        if EXT_ONLY and self.path == "/api/ext/translate":   # Render → 맥 Claude 번역(기계 비밀값 · 사용자 비밀번호 아님)
            try: n = int(self.headers.get("Content-Length", "0"))
            except ValueError: n = -1
            if n < 0 or n > MAX_BODY * 2: return self.send(400, {"error": "bad request"})
            code, r = mac_translate_serve(self.headers.get("X-Mac-Secret") or "", self.rfile.read(n))
            return self.send(code, r)
        if self.path not in (("/api/ext/request",) if EXT_ONLY else ("/api/start", "/api/import", "/api/retranslate")): return self.send(404, {"error": "not found"})
        if not self.authed(): return self.send(401, {"error": "access key required"})
        if self.path == "/api/retranslate":       # 이 브라우저 기록에 남은 임시 번역(Gemini 등)을 맥 Claude 로 다시(2026-12-08)
            try: n = int(self.headers.get("Content-Length", "0"))
            except ValueError: n = -1
            if n < 0 or n > MAX_BODY: return self.send(400, {"error": "bad request"})
            try:
                d = json.loads(self.rfile.read(n))
                items = [{"i": int(x["i"]), "t": str(x["t"])[:1500]} for x in (d.get("items") or []) if str(x.get("t") or "").strip()]
                title = str(d.get("title") or "")[:200]
            except Exception:
                return self.send(400, {"error": "bad request"})
            if not items or len(items) > MACTR_MAX_ITEMS or sum(len(x["t"]) for x in items) > MACTR_MAX_CHARS:
                return self.send(400, {"error": "bad request"})
            now = time.time()
            RETR_LOG[:] = [t for t in RETR_LOG if now - t < 60]
            if len(RETR_LOG) >= 6: return self.send(429, {"error": "busy"})
            if not mac_wanted() or time.time() < MAC_TR["down_until"] or not mac_alive():
                return self.send(503, {"error": MAC_TR.get("why") or "mac_off"})
            RETR_LOG.append(now)
            try:
                with RETR_MU:
                    got = mac_retranslate_items(items, title)
            except Exception:
                return self.send(503, {"error": MAC_TR.get("why") or "mac_busy"})
            return self.send(200, {"translator": "claude-mac", "out": [{"i": i, "ko": (v[0] or "")[:3000] if v[0] else None, "lang": v[1]} for i, v in got.items()]})
        if self.path == "/api/import":            # ⚡ 북마클릿이 보낸 댓글(2026-12-08)
            try: n = int(self.headers.get("Content-Length", "0"))
            except ValueError: n = -1
            if n < 0 or n > IMPORT_MAX: return self.send(413, {"error": "too big", "msg": "보낸 댓글이 너무 많아요."})
            try:
                data = json.loads(self.rfile.read(n))
                c = ext_canon(str(data.get("url", ""))[:2000])
                if not c or c[0] != data.get("platform"): raise ValueError
            except Exception:
                return self.send(400, {"error": "bad request", "msg": "인스타그램 · 도우인 · X · 빌리빌리 게시물에서 보낸 댓글만 받아요."})
            if sum(1 for v in list(JOBS.values()) if v.get("state") in ("starting", "running")) >= MAX_RUNNING:
                return self.send(429, {"error": "busy", "msg": "지금 다른 분석이 여러 개 돌고 있어요. 1~2분 뒤에 다시 눌러 주세요."})
            jid = uuid.uuid4().hex[:10]
            JOBS[jid] = {"t": time.time(), "state": "starting", "msg": "가져온 댓글 정리 중", "collected": 0, "total": 0, "mode": "bookmarklet"}
            threading.Thread(target=run_import, args=(jid, data, c[0], c[1], c[2]), daemon=True).start()
            return self.send(200, {"id": jid})
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY: return self.send(400, {"error": "bad request"})
        try:
            body = json.loads(self.rfile.read(n)); url = str(body.get("url", ""))[:2000]
            mode = "full" if body.get("mode") == "full" else "fast"; force = bool(body.get("force"))
        except Exception:
            return self.send(400, {"error": "bad request"})
        if EXT_ONLY:                              # 맥: 비서 읽기 요청 접수
            code, r = ext_request(url, force)
            return self.send(code, r)
        if ext_is_platform(url):                  # Render: 맥에 요청을 넘겨요(요청 · 결과는 맥에 남음)
            code, b, ct = mac_call("POST", "/api/ext/request", self.headers.get("X-Key") or "",
                                   json.dumps({"url": url, "force": force}).encode("utf-8"))
            try: r = json.loads(b)
            except Exception: r = {"error": "bad gateway"}
            if code == 200: r["ext"] = True
            return self.send(code if code in (200, 400, 401, 429, 503) else 502, r)
        if sum(1 for v in list(JOBS.values()) if v.get("state") in ("starting", "running")) >= MAX_RUNNING:
            return self.send(429, {"error": "busy", "msg": "지금 다른 분석이 여러 개 돌고 있어요. 1~2분 뒤에 다시 눌러 주세요."})
        now = time.time()
        for old in [k for k, v in list(JOBS.items()) if now - v.get("t", now) > 3600]:
            JOBS.pop(old, None)                   # 1시간 넘은 작업 정리
        jid = uuid.uuid4().hex[:10]
        JOBS[jid] = {"t": now, "state": "starting", "msg": "시작", "collected": 0, "total": 0, "mode": mode, "force": force}
        threading.Thread(target=run_job, args=(jid, url), daemon=True).start()
        self.send(200, {"id": jid})


if __name__ == "__main__":
    if EXT_ONLY and not ACCESS_KEY:
        ACCESS_KEY = mac_shared_password()        # 맥: 공통 비밀번호를 키체인에서(값은 어디에도 출력하지 않음)
    if EXT_ONLY and not ACCESS_KEY:
        sys.exit("EXT_ONLY 서버는 Funnel 로 밖에 열리니 ACCESS_KEY(공통 비밀번호) 없이 시작하지 않아요.")
    if not ACCESS_KEY and HOST not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("ACCESS_KEY 가 비어 있어요. 외부에 여는 서버(HOST=%s)는 비밀번호 없이 시작하지 않아요." % HOST)
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print(f"실행 중: http://{HOST}:{PORT}  (종료: Ctrl+C)" + ("  [접속 키 사용]" if ACCESS_KEY else ""))
    if "--no-open" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
