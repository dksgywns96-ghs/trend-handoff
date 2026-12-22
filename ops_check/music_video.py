"""🎵 음악 영상 있는 곡 비율 점검 (총괄 · 2026-12-22 · 사용자 지시 '음악은 무조건 영상으로 나와야 해').
읽기만 · 비용 0 · 네트워크 0. music_taste/out/recs.json 의 추천(items)과 '놓친 인기곡'(missed_top) 줄 중
vids 에 YouTube 영상(video_id)이 있는 곡의 비율을 세요. 100% 미만이면 warn + 없는 곡 이름 · 마지막 시도일을 알려요.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECS = ROOT / "music_taste/out/recs.json"
CACHE = ROOT / "music_taste/cache/yt_video.json"


def _has(x):
    return any((v or {}).get("platform") == "youtube" and (v or {}).get("video_id") for v in (x.get("vids") or []))


def problems():
    d = json.loads(RECS.read_text(encoding="utf-8"))
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    tot = miss_n = 0
    miss = []
    for k in ("items", "missed_top"):
        for x in d.get(k) or []:
            tot += 1
            if not _has(x):
                miss_n += 1
                tried = (cache.get(x.get("id")) or {}).get("tried", "")
                miss.append(f"{(x.get('title') or '?')[:28]}({tried[5:] or '시도 전'})")
    return tot, miss_n, miss


def check(add, ideas, now):
    try:
        tot, miss_n, miss = problems()
    except Exception as e:
        add("warn", "㉜ 음악 영상", f"점검 실행 실패({type(e).__name__})")
        return
    pct = 100 * (tot - miss_n) / tot if tot else 100
    if miss_n == 0:
        add("ok", "㉜ 음악 영상", f"모든 곡에 영상 있음({tot}곡)")
    else:
        add("warn" if pct < 98 else "ok", "㉜ 음악 영상",
            f"영상 있는 곡 {tot - miss_n}/{tot}({pct:.0f}%) · 없는 곡: " + " · ".join(miss[:6]))
        if pct < 100:
            ideas.append(("음악 팀", "영상 없는 곡 채우기", f"{miss_n}곡 · 목표 100%(사용자 지시 12/22)"))


if __name__ == "__main__":
    t, m, ms = problems()
    print(f"영상 있는 곡 {t - m}/{t} · 없는 곡 {m}: " + " · ".join(ms))
