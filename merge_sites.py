"""다른 사이트를 대시보드 주소 아래로 묶는다(사이트 묶기 2·3단계 · 비용 0).

build.py 가 site/ 를 만든 뒤에 실행한다.
    ACCESS_PATH=... python3 merge_sites.py --monthly <youtube-monthly 받은 폴더> --cache <보관 폴더> --deploy-dir <임시 폴더>

- 월별 인기 영상: youtube-monthly 저장소(공개)의 index.html + data/(암호문 .enc · meta.json)만
  site/<ACCESS_PATH>/monthly/ 로 복사. 받기에 실패하면 --cache 의 지난 성공본을 쓰고,
  그것도 없으면 안내 페이지를 둔다. 성공하면 --cache 를 새것으로 바꾼다(Actions cache 로 다음 실행에 넘김).
- 키워드 랭킹(메뉴 갱신 3): trend-keyword-rank 저장소(공개)의 index.html · data.json(암호문) · robots.txt 를
  site/<ACCESS_PATH>/keyword/ 로 복사. 실패 처리는 월별과 같음(--kw-cache 지난 성공본 → 안내 페이지).
- 댓글 분석: pages_functions/comments_proxy.js 를 --deploy-dir/functions/<ACCESS_PATH>/comments/[[path]].js 로 복사.
  wrangler 는 --deploy-dir 에서 실행해 이 함수를 함께 올린다. 비공개 경로 값은 저장소 밖 임시 폴더에만 생긴다.
비공개 경로 값은 출력하지 않는다.
"""
import argparse
import base64
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTICE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>월별 인기 영상</title><style>body{font-family:system-ui,sans-serif;max-width:560px;margin:15vh auto;padding:0 16px;color:#1d1d1f;background:#f7f7f5}
@media (prefers-color-scheme:dark){body{color:#f2f2f2;background:#111}}</style></head>
<body><h1>월별 인기 영상</h1><p>오늘은 월별 자료를 받아 오지 못했어요. 다음 갱신(매일 09:15)에 다시 들어와요.</p><p><a href="../">← 트렌드 랭킹</a></p></body></html>
"""


ICONS = ("favicon.ico", "favicon-32.png", "icon-192.png", "icon-512.png", "apple-touch-icon-180.png")


def _copy_icons(src: Path, dst: Path):
    """하위 사이트 머리말이 상대 경로(favicon.ico 등)로 가리키는 탭 아이콘(12/15): 그 사이트 쪽에 있으면 그것을, 없으면 배포 루트(dst 의 윗 폴더 · 그 윗 폴더 = 빌드 결과 site/ 루트)의 같은 파일을 복사해요. 둘 다 없으면 건너뜀."""
    for f in ICONS:
        for frm in (src / f, dst.parent / f, dst.parent.parent / f):
            if frm.is_file():
                shutil.copy2(frm, dst / f)
                break


def _monthly_ok(d: Path) -> bool:
    return d.is_dir() and (d / "index.html").is_file() and (d / "data" / "meta.json").is_file()


def _copy_monthly(src: Path, dst: Path):
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    shutil.copy2(src / "index.html", dst / "index.html")
    shutil.copytree(src / "data", dst / "data")
    _copy_icons(src, dst)


def merge_monthly(site: Path, src: Path | None, cache: Path | None) -> str:
    dst = site / "monthly"
    if src and _monthly_ok(src):
        _copy_monthly(src, dst)
        if cache:
            _copy_monthly(src, cache)
        return "새로 받음"
    if cache and _monthly_ok(cache):
        _copy_monthly(cache, dst)
        return "받기 실패 → 지난 성공본 사용"
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "index.html").write_text(NOTICE, encoding="utf-8")
    return "받기 실패 → 안내 페이지"


KW_FILES = ("index.html", "data.json", "robots.txt")


def merge_keyword(site: Path, src: Path | None, cache: Path | None) -> str:
    dst = site / "keyword"
    ok = lambda d: d is not None and all((d / f).is_file() for f in KW_FILES[:2])

    def copy(frm: Path, to: Path):
        if to.exists():
            shutil.rmtree(to)
        to.mkdir(parents=True)
        for f in KW_FILES:
            if (frm / f).is_file():
                shutil.copy2(frm / f, to / f)
        _copy_icons(frm, to)

    if ok(src):
        copy(src, dst)
        if cache:
            copy(src, cache)
        return "새로 받음"
    if ok(cache):
        copy(cache, dst)
        return "받기 실패 → 지난 성공본 사용"
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "index.html").write_text(NOTICE.replace("월별 인기 영상", "키워드 랭킹").replace("월별 자료", "키워드 자료"), encoding="utf-8")
    return "받기 실패 → 안내 페이지"


def write_function(deploy_dir: Path, access: str):
    fdir = deploy_dir / "functions" / access / "comments"
    fdir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "pages_functions" / "comments_proxy.js", fdir / "[[path]].js")
    if (ROOT / "pages_functions" / "ev.js").is_file():   # 사용 측정(/_ev · D1 연결 USAGE_DB)
        shutil.copy2(ROOT / "pages_functions" / "ev.js", deploy_dir / "functions" / "_ev.js")
    write_inbox(deploy_dir)


def write_inbox(deploy_dir: Path):
    """접수함(/_inbox): 비밀번호에서 만든 토큰의 해시만 함수에 넣어요. 비밀번호가 없으면 자리표시 그대로(함수가 503)."""
    src = ROOT / "pages_functions" / "inbox.js"
    if not src.is_file():
        return
    code = src.read_text(encoding="utf-8")
    pw = os.environ.get("SITE_PASSWORD", "").strip()
    if pw:
        raw = hashlib.pbkdf2_hmac("sha256", pw.encode(), b"ghs-inbox-token-v1", 200000, 32)
        token = base64.urlsafe_b64encode(raw).rstrip(b"=")
        code = code.replace("__INBOX_TOKEN_SHA256__", hashlib.sha256(token).hexdigest())
    (deploy_dir / "functions").mkdir(parents=True, exist_ok=True)
    (deploy_dir / "functions" / "_inbox.js").write_text(code, encoding="utf-8")
    print("접수함 함수: " + ("준비" if pw else "비밀번호가 없어 꺼진 상태로 넣음"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(ROOT / "site"))
    ap.add_argument("--monthly", default="")
    ap.add_argument("--cache", default="")
    ap.add_argument("--keyword", default="")
    ap.add_argument("--kw-cache", default="")
    ap.add_argument("--deploy-dir", required=True)
    a = ap.parse_args()
    access = os.environ.get("ACCESS_PATH", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,}", access):
        sys.exit("ACCESS_PATH가 없거나 형식이 틀립니다.")
    site = Path(a.site) / access
    if not (site / "index.html").is_file():
        sys.exit("site/<비공개 경로>/index.html 이 없어요. build.py 를 먼저 실행하세요.")
    status = merge_monthly(site, Path(a.monthly) if a.monthly else None, Path(a.cache) if a.cache else None)
    print(f"월별 인기 영상: {status}")
    kst = merge_keyword(site, Path(a.keyword) if a.keyword else None, Path(a.kw_cache) if a.kw_cache else None)
    print(f"키워드 랭킹: {kst}")
    write_function(Path(a.deploy_dir), access)
    print("댓글 분석: 대신 불러오기 함수 준비(…/comments/)")


if __name__ == "__main__":
    main()
