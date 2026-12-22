"""팀 구독 채널(기준 채널)로 키워드를 살펴보는 도우미 — Mac 전용 · 읽기만 · API 호출 없음.

재료(없으면 조용히 건너뜀):
  ../youtube_monthly/ref_channels.json   채널마다 type(roblox · minecraft · animation · other) · words · kids · team
  ../account_tracker/data/tracker.db     videos(제목 · 태그) · video_daily(조회수) — 읽기 전용으로 연다

1) field(title)   → "team"(우리 팀 주제) · "roblox" · "minecraft" · "animation" 또는 None  ('우리 분야' 배지)
2) videos(title)  → 기준 채널 최근 영상 중 키워드가 들어간 것 최대 3개(조회수 순)  (search.list 대신)
채널 목록 자체는 어디에도 내보내지 않아요. 결과(분야 이름 · 영상 id/제목/채널 이름)만 써요.
"""
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF = HERE.parent / "youtube_monthly" / "ref_channels.json"
TRACKER = HERE.parent / "account_tracker" / "data" / "tracker.db"
FIELDS = ("roblox", "minecraft", "animation")
LABEL = {"roblox": "로블록스", "minecraft": "마인크래프트", "animation": "애니메이션", "team": "우리 팀 주제"}
VIDEO_DAYS = 180
# 어느 분야에나 나오는 흔한 낱말 — 이것만 겹쳐서는 '우리 분야'로 보지 않는다
STOP = set("""
funny shorts short viral video videos best new live first moments compilation part episode ep official
trending trend fyp foryou foryoupage tiktok youtube youtuber meme memes edit edits challenge the and for with you your
this that what how why when who game games gaming gameplay play playing vs ft feat full movie music song cover
lol omg wow cute love happy fun day days time life real world top most ever all one two kids kid family
prank pov story storytime react reaction reacts tutorial asmr satisfying vlog daily update news free hd 4k
when like was got are what but can let not just don help man home mom dad bro usa season trailer sister
friend friends dog cat baby dance house show egg night nights dead animal forest steal grow garden escape deer
iron target server fight chapter art cute digital animated cartoon halloween christmas thanksgiving
advent november december january holiday holidays happy thanks pro token outdoors nature relax storm things magic creepy
""".split())


def tokens(text):
    """제목 · 태그의 낱말 + 해시태그 + 붙여 쓴 2~3낱말(grow a garden → growagarden)."""
    low = str(text).lower()
    words = [w for w in re.split(r"[^\w]+", low.replace("#", " ")) if w]
    out = set(words)
    for n in (2, 3):
        out.update("".join(words[i:i + n]) for i in range(len(words) - n + 1))
    return out


def norm(s):
    return re.sub(r"[#\s_\-:'’.!?,()\[\]|/]+", "", str(s).lower())


def _channels():
    try:
        chans = json.loads(REF.read_text(encoding="utf-8")).get("channels") or []
    except (OSError, ValueError):
        return []
    # 아이 대상 채널은 뺀다. 우리 팀 채널은 넣는다(2026-12-07 사용자 지시 · team 표시)
    return [c for c in chans if c.get("id") and not c.get("kids") and not c.get("kidsChannel")]


def _own_ids():
    """계정 추적에서 '우리 팀'으로 표시한 채널(channels.own=1)."""
    if not TRACKER.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True, timeout=10)
        rows = db.execute("SELECT channel_id, title FROM channels WHERE own = 1").fetchall()
        db.close()
        return dict(rows)
    except sqlite3.Error:
        return {}


class Ref:
    def __init__(self):
        chans = _channels()
        self.ok = bool(chans)
        self.type_of = {c["id"]: c.get("type") for c in chans}
        self.name_of = {c["id"]: c.get("title") or "" for c in chans}
        own = _own_ids()
        self.team = {c["id"] for c in chans if c.get("team")} | set(own)
        for ch, title in own.items():
            self.type_of.setdefault(ch, "other")
            self.name_of.setdefault(ch, title or "")
        # 우리 팀 낱말: 팀 채널이 자주 쓰는 낱말(흔한 낱말 · 분야 이름 제외)
        self.team_words = {w for c in chans if c.get("team") for w in (norm(x) for x in c.get("words") or [])
                           if len(w) >= 4 and w not in STOP and w not in FIELDS}
        # 분야 낱말: 한 분야 채널 2곳 이상이 쓰고, 다른 분야 · 기타 채널보다 그 분야에서 두 배 이상 자주 나오는 낱말
        per = defaultdict(Counter)
        for c in chans:
            for w in set(norm(w) for w in c.get("words") or []):
                if len(w) >= 4 and w not in STOP:
                    per[c.get("type")][w] += 1
        self.words = {t: set() for t in FIELDS}
        for w in set().union(*(per[t] for t in FIELDS)):
            best = max(FIELDS, key=lambda t: per[t][w])
            rest = sum(per[t][w] for t in per if t != best)
            if per[best][w] >= 2 and per[best][w] >= 2 * rest:
                self.words[best].add(w)
        self.vids = self._videos()

    def _videos(self):
        if not TRACKER.exists() or not self.type_of:
            return []
        since = (datetime.now(timezone.utc) - timedelta(days=VIDEO_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            db = sqlite3.connect(f"file:{TRACKER}?mode=ro", uri=True, timeout=10)
            rows = db.execute(
                """SELECT v.video_id, v.channel_id, v.title, v.tags, v.is_short,
                          (SELECT views FROM video_daily d WHERE d.video_id = v.video_id ORDER BY date DESC LIMIT 1)
                   FROM videos v WHERE v.published >= ? AND COALESCE(v.live, 0) = 0""", (since,)).fetchall()
            db.close()
        except sqlite3.Error:
            return []
        out = []
        for vid, ch, title, tags, short, views in rows:
            if ch not in self.type_of or not re.fullmatch(r"[\w-]{11}", vid or ""):
                continue
            try:
                tg = " ".join(json.loads(tags or "[]"))
            except ValueError:
                tg = ""
            out.append({"id": vid, "ch": ch, "team": ch in self.team, "title": title or "", "short": bool(short), "views": views or 0,
                        "tok": tokens((title or "") + " " + tg)})
        return out

    def field(self, title):
        """키워드가 기준 채널 분야(로블록스 · 마인크래프트 · 애니메이션)와 겹치면 그 분야."""
        if not self.ok:
            return None
        n = norm(title)
        if len(n) < 4 or n in STOP:
            return None
        # 우리 팀 주제: 팀 채널 영상 제목 · 태그에 2번 이상 나오거나 팀 채널이 자주 쓰는 낱말
        if n not in FIELDS and (n in self.team_words or sum(1 for v in self.vids if v["team"] and n in v["tok"]) >= 2):
            return "team"
        for t in FIELDS:  # 분야 이름이 들어 있으면 그 분야(#robloxedit · #minecraftmemes)
            if t in n and t != "animation":
                return t
        for t in FIELDS:  # 그 분야에서만 두드러진 낱말과 같으면
            if n in self.words[t]:
                return t
        # 기준 채널 최근 영상 제목 · 태그: 그 분야 2곳 이상 · 3개 이상 · 맞은 영상의 60% 이상이 그 분야
        hits = [v for v in self.vids if n in v["tok"]]
        if len(hits) < 3:
            return None
        cnt = Counter(self.type_of[v["ch"]] for v in hits)  # 팀 채널도 자기 분야로 센다
        t, c = cnt.most_common(1)[0]
        chans = {v["ch"] for v in hits if self.type_of[v["ch"]] == t}
        if t in FIELDS and c >= 3 and len(chans) >= 2 and c / len(hits) >= 0.6:
            return t
        return None

    def videos(self, title, k=3):
        """기준 채널 최근 영상 중 키워드가 들어간 것(조회수 순) — 없으면 빈 목록."""
        n = norm(title)
        if len(n) < 4 or n in STOP:
            return []
        hit = [v for v in self.vids if n in v["tok"]]
        hit.sort(key=lambda v: v["views"], reverse=True)
        out, seen = [], set()
        for v in hit:
            if v["ch"] in seen:  # 한 채널 영상만 몰리지 않게
                continue
            seen.add(v["ch"])
            out.append({"id": v["id"], "title": v["title"], "channel": self.name_of.get(v["ch"], ""), "from": "ref"})
            if len(out) >= k:
                break
        return out


if __name__ == "__main__":  # 점검: python3 ref_match.py 키워드…
    import sys
    r = Ref()
    print(f"기준 채널 {len(r.type_of)}곳 · 최근 영상 {len(r.vids)}개 · 분야 낱말 " +
          " · ".join(f"{t} {len(r.words[t])}" for t in FIELDS))
    for q in sys.argv[1:]:
        print(q, "→", r.field(q), [v["title"][:40] for v in r.videos(q)])
