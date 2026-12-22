#!/usr/bin/env python3
"""건강 검진 ⑩ 그림 빈칸 (총괄 · 2026-12-08 · 사용자 지시 '탭 썸네일이 비는 현상 면밀히 체크' · 비용 0 · API 0)

화면이 실제로 그림을 찾는 순서(static/guide.html tbSrc)를 그대로 따라 목록마다 '그림 없는 줄' 몫을 세요.
  · 대시보드: origin/main 을 임시 폴더에 풀어 build.py(암호화 없이 · 1초)로 만든 platform.json 을 읽어요.
    그림 순서 = cover:<h>(빌리·도우인 우리 사본) → img → thumbs_index(줄 주소) → name:<플랫폼>:<이름> → cv(서명 주소 · 금방 만료).
  · 계정 추적: tracker.db 의 TikTok · Instagram 그림 파일 — 파일 없음 · 4KB 미만(까만 빈 그림 의심).
목록 하나가 80% 미만이면 warn 하고, 담당 세션 일감('나아질 점')을 남겨요.
직접 실행: python3 ops_check/thumbs.py  → 표로 보여 줌.
"""
import collections, json, os, shutil, sqlite3, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "⑩ 그림 빈칸"
GOOD = 0.8  # 이 몫 아래면 warn

# 세션 이름(CLAUDE.md 세션 지도) — 검사 직원이 ⑩ 일감을 바로 보낼 곳(사용자 지시 12/8 '실시간으로 처리')
SESS = {"키워드": "키워드 랭킹 · 자료 만들기", "대시보드": "트렌드 대시보드 · 화면·빌드·배포", "계정 추적": "계정 추적", "비서 1": "총괄 비서 1"}
# 목록 → (보이는 이름, 담당 세션, 고칠 길)
OWNER = [
    ("china.", "빌리·도우인", "키워드(cover_local) · 비서 1(cover 읽기)", "비서 읽기 때 cover 를 같이 읽고 키워드가 바로 covers/ 로 받기"),
    ("instagram.month", "Instagram 이번 달 TOP", "키워드", "바깥 순위 사이트 줄을 읽을 때 표지 주소를 같이 받아 thumbs/ 로 저장"),
    ("instagram.spytrend", "Instagram Spytrend", "키워드", "Spytrend 읽기 때 표지 같이 받기"),
    ("instagram.now.topics", "Instagram 주제", "대시보드 · 키워드", "주제의 대표 게시물 표지(같은 주제 첫 영상)로 채우기"),
    ("tiktok.now.hashtag", "TikTok 해시태그", "키워드", "그 태그의 대표 영상 표지(tracker tt_tag_video · Apify 결과 속 영상)로 채우기"),
    ("tiktok.month", "TikTok 이번 달 TOP", "키워드", "thumbs_index 에 빠진 주소를 yt-dlp 표지(cover→dynamicCover→originCover)로 채우기"),
    ("", "기타", "대시보드", "목록 확인"),
]


# 원래 표지가 없는 '글자 목록'(도우인 热点榜 · 热榜 화제어 · 12/8 비서1 확인) — 세지 않아요(고칠 수 없는 경고 방지).
TEXT_ONLY = ("china.month.douyin_hot",)
TEXT_URL = ("/hot/", "/search/", "tophub.today", "douyin.com/topic", "s.weibo.com")


def _textonly(path, x):
    if path.startswith(TEXT_ONLY):
        return True
    u = str(x.get("u") or x.get("url") or "")
    return any(k in u for k in TEXT_URL)


def _owner(path):
    for pre, name, who, how in OWNER:
        if path.startswith(pre):
            return name, who, how
    return OWNER[-1][1:]


def _ok(v):
    return isinstance(v, str) and v.startswith("https://")


def _src(x, page, T):
    u = x.get("u") or x.get("url") or x.get("page")
    h = x.get("h")
    if h and T.get("cover:" + h):
        return "cover"
    if _ok(x.get("img")):
        return "img"
    if str(x.get("img") or "").startswith("../data/market/"):  # 우리 사본 상대 경로(12/16 · 새로 퍼지는 밈 예시)
        return "local"
    if isinstance(x.get("il"), str) and x["il"]:  # 우리 사본 경로(대시보드 12/8 · 소식 카드 등)
        return "local"
    if u and T.get(u):
        return "index"
    for p in (["bilibili", "douyin", "china"] if page == "china" else [page]):
        for n in (x.get("t") or x.get("title"), x.get("o")):
            if n and T.get(f"name:{p}:{str(n).lstrip('#@').strip().lower()}"):
                return "name"
    if _ok(x.get("cv")):
        return "cv"
    if _ok(x.get("thumb")) or _ok(x.get("cover")):
        return "raw"
    return None


def build_platform():
    """origin/main 을 임시 폴더에 풀고 build.py 를 암호화 없이 돌려 platform.json 을 돌려줌(실패하면 None)."""
    tmp = tempfile.mkdtemp(prefix="thumbs_audit_")
    try:
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], capture_output=True, timeout=60)
        a = subprocess.run(["git", "-C", str(ROOT), "archive", "origin/main"], capture_output=True, timeout=60)
        if a.returncode:
            return None
        subprocess.run(["tar", "-x", "-C", tmp], input=a.stdout, capture_output=True, timeout=60)
        env = {k: v for k, v in os.environ.items() if k not in ("SITE_PASSWORD",)}
        env["ACCESS_PATH"] = "local-audit-path-0000000000"
        r = subprocess.run(["python3", "build.py"], cwd=tmp, env=env, capture_output=True, timeout=300)
        p = Path(tmp) / "site" / "local-audit-path-0000000000" / "data" / "platform.json"
        if r.returncode or not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def audit(d):
    """[(목록 경로, 줄 수, Counter(그림 출처))] — 오늘 화면 목록만(hist · months 빼고)."""
    T = d.get("thumbs") or {}
    out = []

    def walk(o, p, page):
        if isinstance(o, list):
            rows = [x for x in o if isinstance(x, dict) and any(k in x for k in ("u", "url")) and not _textonly(p, x)]
            if rows and ".hist." not in p and ".months." not in p:
                out.append((p, len(rows), collections.Counter(_src(x, page, T) for x in rows)))
            for x in o:
                walk(x, p + "[]", page)
        elif isinstance(o, dict):
            for k, v in o.items():
                if p == "" and k in ("thumbs", "dict", "cnwho", "srcst", "brief", "cross", "cxp", "snap_at", "xtrial"):
                    continue
                walk(v, (p + "." + k) if p else k, page or k)

    walk(d, "", "")
    # 같은 경로(목록 여러 개)는 합쳐요
    agg = collections.OrderedDict()
    for p, n, c in out:
        a = agg.setdefault(p, [0, collections.Counter()])
        a[0] += n
        a[1].update(c)
    return [(p, n, c) for p, (n, c) in agg.items()]


def tracker_files():
    """계정 추적 그림 파일: (플랫폼, 영상 수, 파일 없음, 4KB 미만)."""
    db = ROOT / "account_tracker" / "data" / "tracker.db"
    base = ROOT / "account_tracker" / "data" / "thumbs"
    res = []
    if not db.exists():
        return res
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        for plat, table in (("TikTok", "tt_videos"), ("Instagram", "ig_media")):
            if table == "ig_media":  # 목록에서 뺀(active=0) 시험 계정 그림은 화면에 안 나와서 세지 않음(12/14)
                rows = con.execute("select thumb_file from ig_media where handle in (select handle from ig_accounts where active=1)").fetchall()
            else:
                rows = con.execute(f"select thumb_file from {table}").fetchall()
            miss = tiny = 0
            for (f,) in rows:
                if not f or not (base / f).exists():
                    miss += 1
                elif (base / f).stat().st_size < 4096:
                    tiny += 1
            res.append((plat, len(rows), miss, tiny))
        con.close()
    except Exception:
        pass
    return res


# 12/15 키워드 검사: 4KB 미만 57장을 한 색 검사했더니 전부 진짜 단순한 표지(최소 1,181B) → 한 색 그림은 훨씬 작다고 보고 1KB 미만만 의심
MARKET_BLANK_BYTES = 1024


def market_files():
    """origin 의 data/market/thumbs · covers 그림 중 1KB 미만(한 색 · 빈 그림 의심) 개수."""
    out = {}
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "-r", "-l", "origin/main", "data/market/thumbs/", "data/market/covers/"],
                           capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            meta, path = line.split("\t", 1)
            size = meta.split()[-1]
            sub = path.split("/")[2]
            a = out.setdefault(sub, [0, 0, []])
            a[0] += 1
            if size.isdigit() and int(size) < MARKET_BLANK_BYTES:
                a[1] += 1
                if len(a[2]) < 5:
                    a[2].append(path.split("/")[-1])
    except Exception:
        pass
    return out


def deploy_check():
    """대시보드가 배포 뒤 실제 주소에서 그림 파일을 받아 본 결과(data/deploy_check.json · 있으면)."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/deploy_check.json"], capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def check(add, ideas, now):
    tasks = []  # 검사 직원이 바로 보낼 일감 [{to, what, how, n, have}]
    d = build_platform()
    if d is None:
        add("warn", NAME, "대시보드 임시 빌드 실패 — 그림 빈칸을 셀 수 없어요")
    else:
        bad = []
        for p, n, c in audit(d):
            if n < 3:
                continue
            have = n - c.get(None, 0)
            if have / n < GOOD:
                name, who, how = _owner(p)
                bad.append((have / n, p, n, have, name, who, how))
        if not bad:
            add("ok", NAME, "모든 탭 목록 그림 80% 이상")
        else:
            bad.sort()
            groups = collections.OrderedDict()
            for r, p, n, have, name, who, how in bad:
                g = groups.setdefault(name, [0, 0, who, how])
                g[0] += n
                g[1] += have
            add("warn", NAME, " · ".join(f"{k} {g[1]}/{g[0]}" for k, g in groups.items()) + " (그림 있는 줄/전체)")
            for k, g in groups.items():
                ideas.append((g[2], "그림 빈칸", f"{k} 그림 {g[1]}/{g[0]} — {g[3]}"))
                tasks.append({"to": [SESS[w] for w in SESS if w in g[2]], "what": f"{k} 그림 {g[1]}/{g[0]}", "how": g[3]})
    for plat, n, miss, tiny in tracker_files():
        if n and (miss + tiny) / n > 0.03:
            add("warn", NAME, f"계정 추적 {plat} 그림 {n}개 중 파일 없음 {miss} · 빈 그림 의심 {tiny}")
            ideas.append(("계정 추적", "그림 빈칸", f"{plat} 그림 파일 없음 {miss} · 4KB 미만 {tiny} — 다른 표지 후보로 다시 받기"))
            tasks.append({"to": [SESS["계정 추적"]], "what": f"{plat} 그림 파일 없음 {miss} · 빈 그림 의심 {tiny}", "how": "다른 표지 후보로 다시 받기(4KB 미만 · 한 색 거름)"})
        elif n:
            add("ok", NAME, f"계정 추적 {plat} 그림 {n}개 중 빈 것 {miss + tiny}")
    for sub, (n, tiny, ex) in market_files().items():
        if tiny:
            add("warn", NAME, f"data/market/{sub} 그림 {n}장 중 1KB 미만 {tiny}(까만 · 빈 그림 의심 · 예: {', '.join(ex[:3])})")
            tasks.append({"to": [SESS["키워드"]], "what": f"data/market/{sub} 빈 그림 의심 {tiny}장", "how": "다른 표지 후보로 다시 받아 바꾸기(4KB 미만 · 한 색 거름)"})
    dc = deploy_check()
    if dc:
        bad = dc.get("failed") or []
        if bad:
            add("warn", NAME, f"배포된 사이트에서 그림 {dc.get('checked', '?')}개 중 {len(bad)}개 못 받음({dc.get('at', '')})")
            tasks.append({"to": [SESS["대시보드"]], "what": f"배포된 사이트 그림 못 받음 {len(bad)}", "how": "경로 · 복사 · 대체(onerror) 확인"})
        else:
            add("ok", NAME, f"배포된 사이트 그림 {dc.get('checked', '?')}개 모두 열림({dc.get('at', '')})")
    try:
        (ROOT / "ops_check" / "기록" / "thumbs_latest.json").write_text(
            json.dumps({"at": now.strftime("%Y-%m-%dT%H:%M"), "tasks": tasks}, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    d = build_platform()
    if d is None:
        print("임시 빌드 실패")
    else:
        for p, n, c in audit(d):
            none = c.get(None, 0)
            print(f"{(n - none) / n * 100:5.0f}%  없음 {none:3d}/{n:<4d} {p}   " + " ".join(f"{k}:{v}" for k, v in c.items() if k))
    for plat, n, miss, tiny in tracker_files():
        print(f"계정 추적 {plat}: {n}개 · 파일 없음 {miss} · 4KB 미만 {tiny}")
