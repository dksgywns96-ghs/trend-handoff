#!/usr/bin/env python3
"""월별 TOP 100 단골인데 기준 채널 목록에 없는 채널 → 비슷한 채널 '추천 후보' 파일(2026-12-08 · 총괄 지시).

- 형식: 루트 자료형식_후보채널.md (source = monthly_top100)
- 출력: 루트 market_ext/candidates/monthly_top100_YYYY-MM-DD.json (git 밖 · 공개판에 안 올림 · 같은 날은 덮어씀)
- 입력: 공개판 암호화 목록을 푼 폴더(explain_monthly.py 가 하루 한 번 풀 때 같이 불러요)
- 할당량: 월별 전용 키(api_key.txt)로 channels.list(50곳에 1) · 하루 최대 10번. 공용 키 · search.list 는 안 써요.
- field(우리 분야) 판정은 ref_channels.py 와 같은 낱말 비율(그 채널이 TOP 100 에 올린 영상 제목 · 태그) · kids 는 channels.list 의 madeForKids.
"""
import json
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE.parent / "market_ext" / "candidates"
REF_FILE = HERE / "ref_channels.json"
KEY_FILE = HERE / "api_key.txt"
KST = timezone(timedelta(hours=9))
MIN_TIMES = 3        # 최근 3달 TOP 100 에 3번 이상(2번 넘게) 든 채널
MAX_CALLS = 10       # channels.list 하루 상한(50곳씩 → 최대 500곳)
TEAM = {"ghs707x", "ghs_pp", "ghs_dd", "ghs_korea"}
KW = {  # ref_channels.py 와 같음
    "roblox": r"roblox|brookhaven|obby|bloxburg|blox|rbx|로블록스|ロブロックス|roblux|piggy|doors|adopt me",
    "minecraft": r"minecraft|마인크래프트|마크|マイクラ|マインクラフト|creeper|herobrine|mcpe|steve|enderman|майнкрафт",
    "animation": r"animation|animated|anime|toon|cartoon|animatic|애니|アニメ|animação|animación|animacion|анимац|мульт|2d|3d|blender|stickman|countryballs",
}
NAME = {"roblox": "로블록스", "minecraft": "마인크래프트", "animation": "애니"}
GEN = {"": "전체", "anim": "애니메이션", "20": "게임"}


def channels_info(ids, log):
    """channels.list(status · snippet) 로 어린이용 · handle. 키가 없거나 실패하면 빈 값."""
    try:
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        key = ""
    out = {}
    if not key:
        log("후보 채널: 월별 키 파일이 없어 어린이용 확인을 건너뜀")
        return out
    for k in range(0, min(len(ids), MAX_CALLS * 50), 50):
        q = urllib.parse.urlencode({"part": "status,snippet", "id": ",".join(ids[k:k + 50]), "maxResults": 50, "key": key})
        try:
            with urllib.request.urlopen("https://www.googleapis.com/youtube/v3/channels?" + q, timeout=30) as r:
                for c in json.load(r).get("items", []):
                    out[c["id"]] = {"kids": bool(c.get("status", {}).get("madeForKids")),
                                    "handle": c.get("snippet", {}).get("customUrl", "")}
        except Exception as e:  # 키 · 주소는 로그에 쓰지 않음
            log(f"후보 채널: channels.list 실패({type(e).__name__}) · 어린이용 확인은 받은 만큼만")
            break
    return out


def make(plain, log):
    now = datetime.now(KST)
    files = []
    for f in sorted(Path(plain).glob("*.json")):
        m = re.fullmatch(r"(\d{4}-\d{2})_([A-Z]+)(?:_g(\w+))?", f.stem)
        if m:
            files.append((m.group(1), m.group(2), m.group(3) or "", f))
    months = sorted({mo for mo, _, _, _ in files}, reverse=True)[:3]
    try:
        refs = json.loads(REF_FILE.read_text(encoding="utf-8")).get("channels", [])
    except (OSError, ValueError):
        refs = []
    ref_ids = {c.get("id") for c in refs if c.get("id")}
    seen = defaultdict(lambda: {"times": 0, "lists": set(), "videos": {}, "name": ""})
    for mo, reg, g, f in files:
        if mo not in months:
            continue
        try:
            items = json.loads(f.read_text(encoding="utf-8")).get("items", [])
        except (OSError, ValueError):
            continue
        for rank, x in enumerate(items, 1):
            cid = x.get("channelId") or ""
            if not cid.startswith("UC") or cid in ref_ids:
                continue
            s = seen[cid]
            s["times"] += 1
            s["lists"].add(f"{mo} {reg} {GEN.get(g, g)}")
            s["name"] = x.get("channel") or s["name"]
            v = s["videos"].setdefault(x["id"], {"views": 0, "text": "", "anim": False})
            v["views"] = max(v["views"], x.get("views") or 0)
            v["text"] = (x.get("title", "") + " " + " ".join(x.get("tags") or []))
            v["anim"] = v["anim"] or g == "anim"
    cands = sorted((c for c in seen.items() if c[1]["times"] >= MIN_TIMES), key=lambda c: -c[1]["times"])
    info = channels_info([c for c, _ in cands], log)
    items = []
    for cid, s in cands:
        vs = list(s["videos"].values())
        share = {k: sum(1 for v in vs if re.search(p, v["text"], re.I)) / len(vs) for k, p in KW.items()}
        kind = next((k for k in ("roblox", "minecraft", "animation") if share[k] >= 0.3), "")
        if not kind and sum(v["anim"] for v in vs) / len(vs) >= 0.5:
            kind = "animation"
        inf = info.get(cid, {})
        handle = inf.get("handle", "")
        if handle.lstrip("@").lower() in TEAM:
            continue
        best = max(s["videos"].items(), key=lambda kv: kv[1]["views"])[0]
        what = f"{NAME[kind]} 영상을" if kind else "영상을"
        items.append({
            "platform": "youtube", "id": cid, "handle": handle, "name": s["name"],
            "url": f"https://www.youtube.com/channel/{cid}",
            "reason": f"{what} 최근 3달 월별 TOP 100 에 {s['times']}번 올림(영상 {len(vs)}개 · 목록 {len(s['lists'])}곳)",
            "evidence": [{"type": "top100", "from": " · ".join(sorted(s["lists"])[:4]) + (" 외" if len(s["lists"]) > 4 else ""),
                          "count": s["times"], "video_url": f"https://www.youtube.com/watch?v={best}"}],
            "field": bool(kind), "kids": bool(inf.get("kids", False)),
        })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"monthly_top100_{now:%Y-%m-%d}.json"
    out.write_text(json.dumps({"source": "monthly_top100", "made_at": now.isoformat(timespec="seconds"), "items": items},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"후보 채널 {len(items)}곳(분야 {sum(i['field'] for i in items)} · 어린이용 {sum(i['kids'] for i in items)}) → {out.name}"
        f" · channels.list {min(-(-len(cands) // 50), MAX_CALLS) if info else 0}번")
    return out
