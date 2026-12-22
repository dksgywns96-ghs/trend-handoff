#!/usr/bin/env python3
"""'우리 취향' 별점(★0~3) · 총괄 지시 2026-12-08 · 비용 0 · 맥 전용

취향 지문 `account_tracker/taste_profile.json`(계정 추적 세션이 만듦 · 외부 X · 읽기만)으로
영상 하나(제목 · 해시태그 · 계정)에 0~3 점을 매긴다. 밖으로 나가는 것은 **점수 숫자뿐**(지문의 낱말 · 가중치는 내보내지 않음).

점수 = 해시태그 겹침(가장 큰 두 개 가중치 합) + IP 글자 겹침(있으면 0.8) + 계정 가중치
      → 1.6 이상 ★3 · 1.0 이상 ★2 · 0.5 이상 ★1 · 그 밖 0
지문 파일이 없으면 None(점수 칸을 아예 안 붙임).
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = HERE.parent / "account_tracker" / "taste_profile.json"
TAG = re.compile(r"#([^\s#@]+)")


def _norm(s):
    return re.sub(r"[#\s_\-:'’.]", "", str(s or "").lower())


class Taste:
    def __init__(self, prof):
        self.tags = {str(k).lower(): float(v) for k, v in (prof.get("tags") or {}).items()}
        self.ips = [_norm(v) for v in (prof.get("ip_text") or {}).values() if _norm(v)]
        acc = prof.get("accounts") or {}
        self.acc = {}
        for plat in ("tiktok", "instagram"):
            for k, v in (acc.get(plat) or {}).items():
                self.acc[str(k).lower().lstrip("@")] = float(v)

    def raw(self, title, account=None, tags=None):
        tl = [t.lower() for t in (tags or [])] + [t.lower() for t in TAG.findall(title or "")]
        w = sorted({self.tags[t] for t in tl if t in self.tags}, reverse=True)
        s = sum(w[:2])
        n = _norm(title)
        if n and any(ip in n for ip in self.ips):
            s += 0.8
        if account:
            s += self.acc.get(str(account).lower().lstrip("@"), 0.0)
        return s

    def stars(self, title, account=None, tags=None):
        s = self.raw(title, account, tags)
        return 3 if s >= 1.6 else 2 if s >= 1.0 else 1 if s >= 0.5 else 0


def load():
    try:
        return Taste(json.loads(PROFILE.read_text()))
    except (OSError, ValueError, AttributeError):
        return None


def score_month_files(market_dir, log=print):
    """data/market/month_{tiktok,instagram,youtube}_*.json 영상마다 taste(0~3)만 더한다. 바뀐 파일 목록을 돌려준다."""
    t = load()
    if not t:
        return []
    changed = []
    for f in sorted(Path(market_dir).glob("month_*_*.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        n = 0
        for v in (d.get("videos") or {}).values():
            if not isinstance(v, dict):
                continue
            s = 0 if v.get("own") else t.stars(v.get("title"), v.get("account"))
            if v.get("taste") != s:
                v["taste"] = s
                n += 1
        if n:
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
            changed.append(f)
            log(f"  {f.name} 우리 취향 점수 {n}개")
    return changed
