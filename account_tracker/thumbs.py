"""썸네일 그림 파일로 받아 두기 (2026-12-08 · 총괄 지시 '그림 없음 해결' · 비용 0)

- TikTok · Instagram 썸네일 주소는 서명이 붙어 며칠 뒤 만료(403)돼요. 수집 때 받은 주소로 바로 그림을 받아
  맥에 작은 JPEG(긴 변 320px)로 둬요. 새 API 호출은 없고(같은 수집 결과의 주소), 그림 CDN 에서 그림 한 장씩만 받아요.
- 자리: account_tracker/data/thumbs/<종류>/<id>.jpg  (종류: tt = TikTok 영상 · ig = Instagram 게시물)
  DB 칸 thumb_file 에는 'tt/<id>.jpg' 처럼 이 폴더 기준 상대 경로를 적어요.
- 안전: https 만 · 정해진 그림 CDN 주소만(tiktokcdn · cdninstagram · fbcdn 등) · 3MB 까지 · 그림 형식만 · sips 로 줄여 저장.
- 이 폴더는 맥 안에만 있어요(팀 영상 그림 포함 · 밖으로 평문으로 올리지 않음 · 보기 사본엔 암호화 자료 안에만 작게).
"""
import os
import re
import subprocess
import tempfile
import random
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
DIR = HERE / "data" / "thumbs"
KINDS = ("tt", "ig", "bl", "dy", "cn")  # bl · dy = 빌리빌리 · 도우인 영상 표지 · cn = 두 곳 채널 얼굴(12/8)
ID_RE = re.compile(r"[0-9A-Za-z_-]{1,40}")
REL_RE = re.compile(r"(tt|ig|bl|dy|cn)/([0-9A-Za-z_-]{1,40})\.jpg")
HOSTS = ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "ibyteimg.com", "byteimg.com", "muscdn.com",
         "cdninstagram.com", "fbcdn.net",
         "hdslb.com", "biliimg.com", "douyinpic.com", "douyinstatic.com", "douyincdn.com", "douyinvod.com")  # 빌리빌리 · 도우인 그림(12/8)
MAX_BYTES = 3 * 1024 * 1024
TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic", "image/avif"}
SIDE = 320
MIN_BYTES = {"tt": 4096}  # 이보다 작은 그림은 빈 그림으로 보고 다음 후보로(12/8 · TikTok originCover 3KB 빈 그림)
BLANK_CHECK = {"tt"}      # 거의 한 색(까만 · 흰 화면)이면 다음 후보로
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def rel(kind, vid):
    """'tt/<id>.jpg' · 형식이 안 맞으면 None"""
    vid = str(vid or "")
    return f"{kind}/{vid}.jpg" if kind in KINDS and ID_RE.fullmatch(vid) else None


def path_of(r):
    """상대 경로 → 파일 경로(이 폴더 바로 아래만) · 형식이 안 맞으면 None"""
    if not isinstance(r, str) or not REL_RE.fullmatch(r):
        return None
    return DIR / r


def have(kind, vid):
    r = rel(kind, vid)
    return r if r and (DIR / r).is_file() else None


def ok_url(u):
    """https · 정해진 그림 CDN 만 · 사용자 정보(@) · 다른 포트 · 이상한 글자는 거절(보안 점검 12/8)"""
    if not isinstance(u, str) or len(u) > 4000 or any(ord(c) < 33 or c in "\\" for c in u):
        return False
    try:
        s = urlsplit(u)
        port = s.port
        host = urllib.request.Request(u).host
    except ValueError:
        return False
    h = (s.hostname or "").lower()
    if s.username is not None or s.password is not None or "@" in s.netloc or port not in (None, 443) or host.lower() != s.netloc.lower():
        return False
    return s.scheme == "https" and any(h == x or h.endswith("." + x) for x in HOSTS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):  # 넘겨주기도 같은 CDN 안에서만
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl) if ok_url(newurl) else None


_OPENER = urllib.request.build_opener(_NoRedirect)


def blank(path):
    """거의 한 색인 그림인지(32×32 로 줄여 빨강 · 초록 · 파랑 퍼짐을 봄 · PIL 없이 sips BMP) → True | False | None(모름)
    진짜 빈 그림(까만 · 흰 화면)은 퍼짐 0~0.1 · 흰 바탕 글자 · 연한 스케치 · 단색 바탕 그림도 0.8 넘음(12/8 실측)"""
    fd, out = tempfile.mkstemp(prefix=".bl_", suffix=".bmp", dir=str(Path(path).parent))
    os.close(fd)
    try:
        subprocess.run(["/usr/bin/sips", "-z", "32", "32", "-s", "format", "bmp", str(path), "--out", out], capture_output=True, timeout=20, check=True)
        b = Path(out).read_bytes()
        off, w, h, bpp = int.from_bytes(b[10:14], "little"), int.from_bytes(b[18:22], "little", signed=True), \
            abs(int.from_bytes(b[22:26], "little", signed=True)), int.from_bytes(b[28:30], "little")
        if bpp not in (24, 32) or w <= 0 or h <= 0:
            return None
        step, row = bpp // 8, ((w * bpp // 8) + 3) & ~3
        chans = ([], [], [])
        for y in range(h):
            for x in range(w):
                i = off + y * row + x * step
                for k in range(3):
                    chans[k].append(b[i + k])
        sds = []
        for L in chans:
            m = sum(L) / len(L)
            sds.append((sum((v - m) ** 2 for v in L) / len(L)) ** 0.5)
        return max(sds) < 0.5  # 세 색 모두 퍼짐이 거의 0 이면 한 색
    except Exception:
        return None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def bad_file(kind, p):
    """이미 받아 둔 그림이 빈 그림인지(너무 작거나 한 색)"""
    return bool(kind in BLANK_CHECK and p.is_file() and blank(p))


def fetch(kind, vid, url, side=SIDE, strict=True):
    """그림 하나 받아 저장 → 상대 경로 또는 None(실패해도 조용히)
    url 은 주소 하나 또는 후보 목록(앞에서부터 · 너무 작거나 한 색이면 다음 후보 · 12/8)"""
    r = rel(kind, vid)
    if not r:
        return None
    if isinstance(url, (list, tuple)):
        dest = DIR / r
        if dest.is_file():
            return r
        for st in (True, False):  # ① 4KB 넘는 정상 그림 먼저 ② 없으면 작아도 한 색이 아닌 그림(흰 바탕 글자 표지 등)
            for u in url:
                got = fetch(kind, vid, u, side, st)
                if got:
                    return got
        return None
    if not ok_url(url):
        return None
    dest = DIR / r
    if dest.is_file():
        return r
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*"})
        with _OPENER.open(req, timeout=15) as res:
            ct = (res.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct not in TYPES:
                return None
            try:  # 크기를 미리 알려 주면 3MB 넘는 그림(TikTok 원본 표지 약 7MB 등)은 받지 않고 바로 다음 후보로(12/15 · 몰림 줄이기)
                if int(res.headers.get("Content-Length") or 0) > MAX_BYTES:
                    return None
            except ValueError:
                pass
            buf, end = bytearray(), time.monotonic() + 30  # 전체 30초 · 3MB 까지
            while len(buf) <= MAX_BYTES and time.monotonic() < end:
                chunk = res.read(65536)
                if not chunk:
                    break
                buf += chunk
            else:
                return None
            body = bytes(buf)
        if len(body) < max(300, MIN_BYTES.get(kind, 0) if strict else 0) or len(body) > MAX_BYTES:
            return None
        fd, src = tempfile.mkstemp(dir=dest.parent, prefix=".in_")
        os.close(fd)
        fd, out = tempfile.mkstemp(dir=dest.parent, prefix=".out_", suffix=".jpg")
        os.close(fd)
        try:
            Path(src).write_bytes(body)
            subprocess.run(["/usr/bin/sips", "-Z", str(int(side)), "-s", "format", "jpeg", "-s", "formatOptions", "75", src, "--out", out],
                           capture_output=True, timeout=30, check=True)
            if Path(out).is_file() and Path(out).stat().st_size > 200:
                if kind in BLANK_CHECK and blank(out):
                    return None  # 빈 그림은 저장하지 않음 → 다음 후보
                os.replace(out, dest)
                return r
        finally:
            for p in (src, out):
                try:
                    os.unlink(p)
                except OSError:
                    pass
    except Exception:  # noqa: BLE001 — 만료 · 403 · 형식 오류는 건너뜀(다음 수집 때 새 주소로 다시)
        return None
    return None


FFMPEG = "/opt/homebrew/bin/ffmpeg"


def save_local(kind, vid, src, side=SIDE):
    """맥 안 그림 파일(src) → 줄여 저장(빈 그림이면 버림) → 상대 경로 또는 None"""
    r = rel(kind, vid)
    if not r or not Path(src).is_file():
        return None
    dest = DIR / r
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, out = tempfile.mkstemp(dir=dest.parent, prefix=".out_", suffix=".jpg")
    os.close(fd)
    try:
        subprocess.run(["/usr/bin/sips", "-Z", str(int(side)), "-s", "format", "jpeg", "-s", "formatOptions", "75", str(src), "--out", out],
                       capture_output=True, timeout=30, check=True)
        if Path(out).stat().st_size > 200 and not blank(out):
            os.replace(out, dest)
            return r
    except Exception:
        return None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass
    return None


def frame(kind, vid, src, duration=None, side=SIDE):
    """표지 후보가 모두 빈 그림일 때(12/8 · Glitch 처럼 첫 장면이 까만 영상): 영상의 1초 · 1/4 · 1/2 지점 장면을 그림으로.
    src = 맥 안 영상 파일 또는 그림 CDN https 주소(ok_url 통과 · ffmpeg 는 https 만 · 20초 제한) → 상대 경로 또는 None"""
    if not os.path.exists(FFMPEG) or not rel(kind, vid):
        return None
    if not (isinstance(src, str) and (ok_url(src) or Path(src).is_file())):
        return None
    if ok_url(src):  # 영상 주소는 먼저 맥 임시 파일로(넘겨주기도 같은 CDN 안에서만 · 25MB 까지 · 검토 12/8) → ffmpeg 는 로컬 파일만
        fd, vtmp = tempfile.mkstemp(dir=str(DIR), prefix=".fr_v_", suffix=".mp4")
        os.close(fd)
        try:
            req = urllib.request.Request(src, headers={"User-Agent": UA})
            with _OPENER.open(req, timeout=20) as res, open(vtmp, "wb") as f:
                n, end = 0, time.monotonic() + 60
                while time.monotonic() < end:
                    chunk = res.read(262144)
                    if not chunk:
                        break
                    n += len(chunk)
                    if n > 25 * 1024 * 1024:
                        return None
                    f.write(chunk)
            return frame(kind, vid, vtmp, duration, side)
        except Exception:
            return None
        finally:
            try:
                os.unlink(vtmp)
            except OSError:
                pass
    d = duration if isinstance(duration, (int, float)) and duration > 0 else None
    times = [1.0] + ([round(d * 0.25, 2), round(d * 0.5, 2)] if d and d > 4 else [3.0])
    fd, out = tempfile.mkstemp(dir=str(DIR), prefix=".fr_", suffix=".jpg")
    os.close(fd)
    try:
        for t in times:
            args = [FFMPEG, "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file", "-f", "mp4",
                    "-ss", str(t), "-i", "file:" + str(src), "-frames:v", "1", "-vf", f"scale={int(side)}:-2", out]
            try:
                subprocess.run(args, capture_output=True, timeout=40, check=True)
            except Exception:
                continue
            if Path(out).is_file() and Path(out).stat().st_size > 500:
                r = save_local(kind, vid, out, side)
                if r:
                    return r
        return None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def fetch_many(jobs, limit=1500, workers=4, side=SIDE, gap=0.0):
    """jobs = [(kind, id, url)] → {id: 상대 경로} (받은 것 · 이미 있던 것). 없는 것만 받아요.
    gap > 0 이면 한 장씩 차례로 받고 장 사이에 gap~2·gap 초 쉼(12/15 · 보기 사본 회차의 몰림 줄이기)"""
    todo, done, seen = [], {}, set()
    for kind, vid, url in jobs:
        h = have(kind, vid)
        if h:
            done[str(vid)] = h
            continue
        urls = [u for u in (url if isinstance(url, (list, tuple)) else [url]) if ok_url(u)]
        if urls and len(todo) < limit and (kind, str(vid)) not in seen:  # 같은 그림은 한 번만(겹쳐 쓰기 방지)
            seen.add((kind, str(vid)))
            todo.append((kind, str(vid), urls if len(urls) > 1 else urls[0]))
    if todo and gap > 0:
        for i, (kind, vid, u) in enumerate(todo):
            if i:
                time.sleep(random.uniform(gap, gap * 2))
            r = fetch(kind, vid, u, side=side)
            if r:
                done[vid] = r
    elif todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for (kind, vid, _u), r in zip(todo, ex.map(lambda j: fetch(*j, side=side), todo)):
                if r:
                    done[vid] = r
    return done
