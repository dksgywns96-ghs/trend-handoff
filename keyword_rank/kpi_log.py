"""키워드 몫 '범위 · 신뢰도 숫자' 매일 한 줄 기록(총괄 12/14) → history/kpi_log.json (맥 전용 · 90일). 비용 0 · 읽기만.
숫자: IP 대조율 · 음원 대조율 · 해시태그 대조율(TikTok · IG) · views_check 표본 수 · 시간당 '지금' 비율(목록 평균) · 표지 360px 이상 비율."""
import json
import struct
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
M = Path.home() / "trend-explain-repo" / "data" / "market"
LOG = HERE / "history" / "kpi_log.json"


def j(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def cover_pct():
    ok = tot = 0
    for p in (M / "covers").glob("*.webp"):
        b = p.read_bytes()[:40]
        kind = b[12:16]
        if kind == b"VP8 ":
            w, h = (x & 0x3FFF for x in struct.unpack("<HH", b[26:30]))
        elif kind == b"VP8X":
            w, h = (int.from_bytes(b[i:i + 3], "little") + 1 for i in (24, 27))
        elif kind == b"VP8L":
            n = int.from_bytes(b[21:25], "little")
            w, h = (n & 0x3FFF) + 1, ((n >> 14) & 0x3FFF) + 1
        else:
            continue
        tot += 1
        ok += max(h, w) >= 360
    for p in (M / "covers").glob("*.jpg"):
        b = p.read_bytes()
        i = 2
        while i < len(b) - 9:
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                tot += 1
                ok += max(h, w) >= 360
                break
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return round(100 * ok / tot, 1) if tot else None


def run():
    vp = j(M / "vph.json", {}).get("lists", {})
    vc = sorted(M.glob("views_check_2*.json"))
    vcs = (j(vc[-1], {}).get("summary") or {}) if vc else {}
    row = {"ip_recall": j(M / "recall_ip.json", {}).get("recall_pct"), "music_recall": j(M / "recall_music.json", {}).get("recall_pct"),
           "tag_recall_tiktok": (j(M / "recall_hashtag.json", {}).get("tiktok") or {}).get("recall_pct"),
           "tag_recall_ig": (j(M / "recall_hashtag.json", {}).get("instagram") or {}).get("recall_pct"),
           "views_check_n": {p: v.get("videos") for p, v in vcs.items()},
           "vph_now_pct_avg": round(sum(v.get("vph_pct", 0) for v in vp.values()) / len(vp), 1) if vp else None,
           "cover_360_pct": cover_pct()}
    d = j(LOG, {})
    d[date.today().isoformat()] = row
    for k in sorted(d)[:-90]:
        d.pop(k)
    LOG.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return row


if __name__ == "__main__":
    print(run())
