"""우리 사본 표지(covers/)의 해상도 올리기(총괄 12/14 · 카드 화질) — 원본 주소에서 더 큰 판을 받아 긴 변 640 · 품질 80 으로 바꿔 저장.

- 주소 아는 사본만(data/market 줄의 cover + cover_local). 서명 주소(도우인 · TikTok · IG)는 만료라 그대로 둠 · 원본이 더 작으면 그대로.
- 큰 판 주소: YouTube i.ytimg.com = maxresdefault → hq720 → sddefault / 빌리 hdslb = @ 뒤를 @720w.jpg / Apple mzstatic = 600x600bb / X pbs.twimg.com = name=large
- 진행 기록 history/cover_upsize_done.json {covers/…: "바꿈"|"작음"|"실패"|"건너뜀"} — 두 번 안 함 · 한 번에 MAX_RUN 장 · 묶음마다 push.
- `python3 cover_upsize.py --dry` 는 대상 수만.
"""
import json
import re
import struct
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"
DONE = HERE / "history" / "cover_upsize_done.json"
MAX_RUN = 700
PX, Q = 640, 80


def jpeg_dim(b):
    i = 2
    while i < len(b) - 9:
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return None


def variants(u):
    """큰 판 후보 주소들(큰 것 먼저) · 서명 주소 등 바꿀 수 없으면 []."""
    h = urlparse(u).netloc
    if h.endswith("ytimg.com"):
        m = re.search(r"/vi(?:_webp)?/([\w-]{11})/", u)
        if m:
            vid = m.group(1)
            return [f"https://i.ytimg.com/vi/{vid}/{n}.jpg" for n in ("maxresdefault", "hq720", "sddefault")]
    if h.endswith("hdslb.com"):
        return [u.split("@")[0] + "@720w.jpg", u.split("@")[0]]
    if h.endswith("mzstatic.com"):
        return [re.sub(r"/\d+x\d+(bb|cc|sr)?(-\d+)?\.(jpg|png|webp)$", r"/600x600bb.jpg", u)]
    if h == "pbs.twimg.com":
        return [re.sub(r"[?&]name=\w+", "", u) + ("&" if "?" in u else "?") + "name=large"]
    if h.endswith("soundcharts.com"):
        return [u]
    return []


def pairs():
    loc = {}

    def walk(x):
        if isinstance(x, dict):
            cl = x.get("cover_local")
            cu = x.get("cover") or x.get("thumb")
            if isinstance(cl, str) and cl.startswith("covers/") and cl.endswith(".jpg") and isinstance(cu, str) and cu.startswith("http"):
                loc.setdefault(cl, cu)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for f in sorted(M.glob("*.json"), reverse=True):  # 새 파일 주소가 먼저(서명 주소가 덜 낡음)
        try:
            walk(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return loc


def run(dry=False, log=print):
    import china_explain
    import market_upload as mu
    done = json.loads(DONE.read_text()) if DONE.exists() else {}
    todo = []
    cnt = {"서명 주소(그대로)": 0}
    for cl, u in pairs().items():
        if cl in done:
            continue
        v = variants(u)
        if not v:
            cnt["서명 주소(그대로)"] += 1
            continue
        todo.append((cl, v))
    log(f"올릴 수 있는 후보 {len(todo)}장 · 서명 주소라 그대로 {cnt['서명 주소(그대로)']}장 · 이미 처리 {len(done)}장")
    if dry or not todo:
        return done
    lock = china_explain.lock_wait()
    if not lock:
        log("잠금을 못 얻음 · 다음에")
        return done
    changed_n = 0
    try:
        china_explain.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
        batch = []
        for cl, vs in todo[:MAX_RUN]:
            out = M / cl
            cur = jpeg_dim(out.read_bytes()) if out.exists() else None
            cur_max = max(cur) if cur else 0
            if cur_max >= PX:
                done[cl] = "작음" if False else "이미 큼"
                continue
            res = "실패"
            for u in vs:
                body = mu.fetch_image(u)
                if not body:
                    continue
                with tempfile.TemporaryDirectory() as td:
                    tmp = Path(td) / "n.jpg"
                    if not mu.save_small(body, tmp, PX, Q):
                        continue
                    nd = jpeg_dim(tmp.read_bytes())
                    if nd and max(nd) > cur_max * 1.2 and tmp.stat().st_size > 4096:
                        out.write_bytes(tmp.read_bytes())
                        res = "바꿈"
                        batch.append(f"data/market/{cl}")
                        changed_n += 1
                        break
                    res = "작음"  # 원본도 작거나 비슷 · 그대로 둠
            done[cl] = res
            if len(batch) and len(batch) % 150 == 0:
                DONE.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        DONE.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        if batch:
            china_explain.git(REPO, "add", "--", *batch)
            china_explain.git(REPO, "commit", "-q", "-m", f"market: 표지 사본 큰 판으로 {changed_n}장(긴 변 {PX} · 12-14)\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")
            for _ in range(3):
                if china_explain.git(REPO, "push", "-q", "origin", "main").returncode == 0:
                    log(f"올림 {changed_n}장")
                    break
                china_explain.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
    finally:
        lock.close()
    return done


if __name__ == "__main__":
    d = run(dry="--dry" in sys.argv)
    from collections import Counter
    print(Counter(d.values()))
