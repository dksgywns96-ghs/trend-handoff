#!/usr/bin/env python3
"""기준 채널 목록 만들기(2026-12-07 · 내 컴퓨터에서만 · 결과 파일은 공개 사이트에 평문으로 올리지 않음)

- 입력: 루트 '구독채널_후보_2026-12-07.md'(팀 계정 구독 채널 · @핸들)
- 각 채널: channels.list(1) → 업로드 목록 최근 50개 playlistItems(1) → videos.list(1)로 제목·태그·분류·어린이용 여부 확인
  (search.list 는 쓰지 않음 · 채널당 약 3 · 237곳 약 710)
- 종류: roblox(로블록스) · minecraft(마인크래프트) · animation(애니) · other(기타) — 최근 영상 제목·태그 낱말 비율로 나눔
- 어린이용(madeForKids) 채널은 기준에서 뺌. 우리 팀 채널(team)은 빌드가 후보에 넣음(2026-12-07 사용자 지시)
- 결과: ref_channels.json  (build_site.py 가 읽어 암호화해서 공개 저장소에 둠 · 평문은 이 폴더에만)
사용: python3 ref_channels.py [구독채널 파일]
"""
import json, os, re, sys
from collections import Counter
import server as S

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(S.BASE, "..", "구독채널_후보_2026-12-07.md")
OUT = os.path.join(S.BASE, "ref_channels.json")
TEAM = {"@GHS707x", "@GHS_PP", "@GHS_DD"}
KW = {
    "roblox": r"roblox|brookhaven|obby|bloxburg|blox|rbx|로블록스|ロブロックス|roblux|piggy|doors|adopt me",
    "minecraft": r"minecraft|마인크래프트|마크|マイクラ|マインクラフト|creeper|herobrine|mcpe|steve|enderman|майнкрафт",
    "animation": r"animation|animated|anime|toon|cartoon|animatic|애니|アニメ|animação|animación|animacion|анимац|мульт|2d|3d|blender|stickman|countryballs",
}
STOP = set("the a an of to in and or is it on for with my me you i we this that be at by from your our new vs shorts short video part ep official".split())

text = open(SRC, encoding="utf-8").read()
groups, handles = {}, []
for sec in re.split(r"\n## ", text)[1:]:
    name = sec.split()[0]
    for h in re.findall(r"(@[^\s,()]+)\(", sec):
        if h not in groups:
            groups[h] = name
            handles.append(h)

try:
    old = {c["handle"]: c for c in json.load(open(OUT, encoding="utf-8")).get("channels", [])}
except (OSError, ValueError):
    old = {}

out, used0 = [], S.quota_used()
for h in handles:
    if h in old and old[h].get("id"):
        out.append(old[h])  # 이미 확인한 채널은 다시 부르지 않음
        continue
    c = {"handle": h, "hint": groups[h], "team": h in TEAM}
    try:
        v = S.yt_get("channels", {"part": "id,snippet,contentDetails,status,statistics", "forHandle": h}); S.quota_add(1)
        it = (v.get("items") or [None])[0]
        if not it:
            c["error"] = "not_found"; out.append(c); continue
        c.update(id=it["id"], title=it["snippet"].get("title", ""), country=it["snippet"].get("country", ""),
                 subs=int(it.get("statistics", {}).get("subscriberCount", 0) or 0),
                 kidsChannel=bool(it.get("status", {}).get("madeForKids")))
        up = it["contentDetails"]["relatedPlaylists"]["uploads"]
        p = S.yt_get("playlistItems", {"part": "contentDetails", "playlistId": up, "maxResults": 50}); S.quota_add(1)
        ids = [x["contentDetails"]["videoId"] for x in p.get("items", [])]
        vs = []
        if ids:
            r = S.yt_get("videos", {"part": "snippet,status", "id": ",".join(ids)}); S.quota_add(1)
            vs = r.get("items", [])
        n = max(len(vs), 1)
        share, words, kids, cat1 = {}, Counter(), 0, 0
        for k, pat in KW.items():
            share[k] = sum(1 for x in vs if re.search(pat, (x["snippet"].get("title", "") + " " + " ".join(x["snippet"].get("tags") or [])), re.I)) / n
        for x in vs:
            kids += bool(x.get("status", {}).get("madeForKids"))
            cat1 += x["snippet"].get("categoryId") == "1"
            for w in re.findall(r"[#]?[\w가-힣ぁ-んァ-ン一-龥]{3,}", x["snippet"].get("title", "").lower()):
                w = w.lstrip("#")
                if w not in STOP and not w.isdigit():
                    words[w] += 1
        c["kids"] = c["kidsChannel"] or kids / n >= 0.5
        if share["roblox"] >= 0.3:
            t = "roblox"
        elif share["minecraft"] >= 0.3:
            t = "minecraft"
        elif share["animation"] >= 0.3 or cat1 / n >= 0.5:
            t = "animation"
        else:
            t = "other"
        c.update(type=t, share={k: round(x, 2) for k, x in share.items()}, cat1=round(cat1 / n, 2),
                 recent=len(vs), words=[w for w, _ in words.most_common(15)])
    except S.ApiError as e:
        c["error"] = e.code
        out.append(c)
        if e.code == "quota":
            print("사용량이 끝나 여기서 멈춰요(다시 실행하면 이어서 해요).")
            out += [{"handle": x, "hint": groups[x], "team": x in TEAM} for x in handles[handles.index(h) + 1:] if x not in {o["handle"] for o in out}]
            break
        continue
    out.append(c)

use = [c for c in out if c.get("id") and not c.get("team") and not c.get("kids")]
json.dump({"made": S.datetime.now(S.KST).isoformat(), "source": os.path.basename(SRC), "channels": out},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("채널", len(out), "· 기준으로 쓸 곳", len(use), "· 종류", dict(Counter(c.get("type", "?") for c in use)),
      "· 빠짐(어린이용)", sum(1 for c in out if c.get("kids")), "· 못 찾음", sum(1 for c in out if c.get("error")),
      "· 사용량", S.quota_used() - used0)
