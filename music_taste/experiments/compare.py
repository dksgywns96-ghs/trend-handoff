#!/usr/bin/env python3
"""시험(총괄 지시 12/8): 추천 고르기 단계를 세 가지로 돌려 숫자로 비교해요. 결과 파일만 쓰고 recs.json 은 안 건드려요.

A = 지금(sonnet · 기억으로만) · B = sonnet + 공식 차트 곡 목록을 후보로 줌 · C = opus · 기억으로만
같은 씨앗 묶음 3개(creepy · indie · jpop 첫 묶음)로 · 재는 것: 걸린 시간 · 받은 곡 수 · iTunes 확인률 ·
지금 유행 곡 수 · 씨앗과 겹침 · 같은 가수 겹침 · 취향 맞음(가린 채 sonnet 심사 1~5).
"""
import json
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import recommend as R  # noqa: E402

OUT = HERE / "experiments" / "compare_result.json"

CAND_NOTE = """

참고 후보(지금 공식 차트 · YouTube 차트 · Apple Music 등에 실제로 있는 곡 · 우리 취향과 상관없이 모은 것):
{cands}
- 위 후보 중 씨앗과 닮은 곡이 있으면 골라도 돼(없으면 안 골라도 됨). 후보 밖 곡도 괜찮아. 고른 곡이 후보에서 왔으면 "from_list": true.
"""


def ask(model, mood, ss, cands=None):
    prompt = R.REC_PROMPT.format(mood=mood, n=R.PER_GROUP, seeds=R.seed_lines(ss))
    if cands:
        prompt += CAND_NOTE.format(cands="\n".join(cands))
    old = R.MODEL
    R.MODEL = model
    t0 = time.time()
    try:
        arr = R.claude_json(prompt)
    finally:
        R.MODEL = old
    return arr, time.time() - t0


JUDGE = """아래 '씨앗'(우리 팀이 좋아하는 곡)을 보고, 후보 곡마다 이 팀 취향과 얼마나 맞는지 1~5로 매겨 줘.
(5 = 씨앗과 분위기 · 질감이 아주 닮았고 2차창작 애니메이션 쇼츠에 바로 쓸 만함 · 1 = 전혀 안 맞음 · 모르는 곡이면 제목 · 가수로 짐작)
답은 JSON 배열만: [{{"k":"후보 번호","fit":4}}]

씨앗:
{seeds}

후보:
{items}
"""


def main():
    seeds = R.load_seeds()
    sidx = R.seed_index(seeds)
    gs = R.groups(seeds)
    pick = []
    for m in ("creepy", "indie", "jpop"):
        pick.append(next(g for g in gs if g[0] == m))
    trend = R.load_trending()
    tidx = {}
    for r in trend:
        tidx.setdefault(R.norm(r["title"]), []).append(r)
    # 공식 차트 후보(공식 등급만 · 위 30위 · 겹침 빼고 최대 150곡)
    seen, cands = set(), []
    for r in sorted(trend, key=lambda r: r.get("rank") or 99):
        if R.source_of(r["platform"], r.get("chart"), r.get("src") or "")[1] != "공식" or (r.get("rank") or 99) > 30:
            continue
        k = (R.norm(r["title"]), R.norm(r["artist"]))
        if k not in seen:
            seen.add(k)
            cands.append(f"- {r['title']} — {r['artist']}")
    cands = cands[:150]
    icache = R.jload(R.ITUNES, {})
    res = {"groups": [m for m, _ in pick], "n_cands": len(cands), "variants": {}}
    allrec = []
    for name, model, use_c in (("A_sonnet", "sonnet", False), ("B_sonnet_후보", "sonnet", True), ("C_opus", "opus", False)):
        st = {"secs": 0.0, "got": 0, "itunes": 0, "trending": 0, "seed_dup": 0, "artist_dup": 0, "from_list": 0, "songs": []}
        for mood, ss in pick:
            try:
                arr, secs = ask(model, mood, ss, cands if use_c else None)
            except Exception as e:  # noqa: BLE001
                R.log(f"{name} {mood} 실패 {type(e).__name__}")
                continue
            st["secs"] += secs
            arts = []
            for x in arr:
                t, a = str(x.get("title") or ""), str(x.get("artist") or "")
                if not t or not a:
                    continue
                st["got"] += 1
                if R.is_seed(t, a, sidx):
                    st["seed_dup"] += 1
                if any(R.art_match(a, {p}) for p in arts):
                    st["artist_dup"] += 1
                arts.append(R.norm(a))
                hit = R.itunes_find(t, a, x.get("mood") or mood, icache)
                tr = bool(R.trend_tags(t, a, tidx))
                st["itunes"] += bool(hit)
                st["trending"] += tr
                st["from_list"] += bool(x.get("from_list"))
                st["songs"].append({"mood": mood, "title": t, "artist": a, "itunes": bool(hit), "trending": tr})
                allrec.append((name, mood, t, a))
        R.jsave(R.ITUNES, icache)
        res["variants"][name] = st
        R.log(f"{name}: {st['got']}곡 · {st['secs']:.0f}초 · iTunes {st['itunes']} · 유행 {st['trending']}")
    # 가린 채 심사(묶음마다 세 방식 곡을 섞어서)
    fits = {}
    for mood, ss in pick:
        rows = [r for r in allrec if r[1] == mood]
        random.Random(7).shuffle(rows)
        items = "\n".join(f"c{i}: {t} — {a}" for i, (_, _, t, a) in enumerate(rows))
        try:
            arr = R.claude_json(JUDGE.format(seeds=R.seed_lines(ss), items=items))
        except Exception as e:  # noqa: BLE001
            R.log(f"심사 실패 {type(e).__name__}")
            continue
        for x in arr:
            m = re.match(r"c?(\d+)", str(x.get("k") or ""))
            if m and int(m.group(1)) < len(rows) and str(x.get("fit") or "").isdigit():
                fits.setdefault(rows[int(m.group(1))][0], []).append(int(x["fit"]))
    for name, st in res["variants"].items():
        f = fits.get(name) or []
        st["fit_avg"] = round(sum(f) / len(f), 2) if f else None
        st["fit_n"] = len(f)
        st["itunes_rate"] = round(st["itunes"] / st["got"], 2) if st["got"] else None
    R.jsave(OUT, res)
    for name, st in res["variants"].items():
        print(f"{name}: 곡 {st['got']} · 시간 {st['secs']:.0f}초 · iTunes 확인률 {st['itunes_rate']} · 유행 {st['trending']} · "
              f"씨앗 겹침 {st['seed_dup']} · 같은 가수 {st['artist_dup']} · 후보에서 {st['from_list']} · 취향 맞음 {st['fit_avg']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
