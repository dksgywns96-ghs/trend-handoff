"""연예인 · 유명인 · 정치인 · 뉴스 매체 Instagram 계정 거르기(12/21 사용자 결정 '연예인 계정 빼줘' · 총괄 일감)

- 어디에: Instagram 계정을 **자동으로** 추적에 넣는 입구 — 비슷한 채널 7일 시험(suggest.trial) · 놓친 영상 보강(missed_fill) ·
  참고 릴스를 올린 계정(scene_ai.ig_uploader · 'out' 만 거름 · 사용자가 고른 영상이라 '의심'은 그대로 넣음).
  우리 팀 · 사용자가 직접 넣은 계정 · 이미 추적 중인 계정 · 사용자 저장 목록(ig_ref · ig_personal)은 건드리지 않아요.
- 재료: 이미 받는 business_discovery 의 이름 · 소개글(biography · 같은 호출에 칸만 더함) · 팔로워 수. 새 API 호출 0 · 비용 0.
  (business_discovery 에는 인증 표시 · 'Public Figure' 같은 분류 칸이 없어서 쓰지 않아요.)
- 판정: 'out' = 확실(자동 추가 안 함) · 'maybe' = 연예인 의심(자동 추가 안 함 · 추천 후보에는 표시와 함께 남아 [추가]로 넣을 수 있음) · None.
  확실한 말(배우 · 가수 · 아이돌 · 정치인 · 뉴스 매체 등)이 있고 팔로워 10만 이상이면 'out'. 게임 · 애니 · 크리에이터 말이 같이 있거나
  팔로워가 적거나 모르면 'maybe'. 'official' · '공식' 만 있으면 팔로워 100만 이상일 때 'maybe'.
  우리 분야 말 없이 팔로워 2천만 이상이면 'maybe'(큰 스타는 소개글에 직업을 안 쓰는 일이 많아서).
- 장부: celeb_log 표(입구 · 판정 · 까닭) + logs/celeb_filter.log 한 줄. 원자료는 지우지 않아요.
"""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "logs" / "celeb_filter.log"
KST = timezone(timedelta(hours=9))
OUT_FOLLOWERS = 100_000
OFFICIAL_FOLLOWERS = 1_000_000
HUGE_FOLLOWERS = 20_000_000   # 우리 분야 말이 없고 이만큼 크면 '의심'(자동 추가만 안 함 · 후보에는 남음)

# 확실한 말(연예인 · 유명인 · 정치인) — 영어는 낱말 경계
_STRONG_EN = (r"actor|actress|singer|singer[- ]songwriter|rapper|k-?pop idol|idol group|girl ?group|boy ?group|"
              r"politician|senator|congressman|congresswoman|member of parliament|\bmp\b|governor|mayor of|"
              r"footballer|soccer player|basketball player|baseball player|olympian|olympic (?:gold )?medalist|professional athlete|"
              r"tv host|television host|news anchor|comedian|celebrity|public figure")
_STRONG_KO = r"배우|가수|아이돌|래퍼|걸그룹|보이그룹|국회의원|정치인|도지사|대통령|방송인|개그맨|개그우먼|아나운서|국가대표|축구선수|야구선수|농구선수"
_STRONG_JA_ZH = r"俳優|女優|歌手|アイドル|タレント|政治家|議員|演员|偶像|明星"
_AGENCY = (r"hybe|big ?hit music|sm ?entertainment|jyp|yg ?entertainment|starship ?ent|pledis|cube ?ent|ador\b|belift|source music|"
           r"kakao ?entertainment|fnc ?ent|antenna|mystic ?story|ist ?ent|wm ?ent|rbw|kq ?ent|stone music|하이브|소속사")
STRONG_RE = re.compile(rf"(?<![a-z])(?:{_STRONG_EN})(?![a-z])|{_STRONG_KO}|{_STRONG_JA_ZH}|(?<![a-z])(?:{_AGENCY})", re.I)
# 뉴스 매체(게임 · 애니 소식 계정은 빼지 않게 '확실한 매체' 말만)
NEWS_RE = re.compile(r"breaking news|journalist|reporter|periodista|journaliste|기자|newspaper|news ?network|news ?agency|news ?channel|official news|journalism|"
                     r"뉴스|언론|신문|일보|방송사|통신사|新聞|ニュース|新闻", re.I)
# 같이 있으면 '확실'에서 '의심'으로 내림(우리 분야 · 크리에이터)
SOFT_RE = re.compile(r"roblox|minecraft|fortnite|gaming|gamer|\bgames?\b|anime|manga|animation|animator|cosplay|vtuber|streamer|"
                     r"youtuber|tiktoker|content creator|creator|voice actor|seiyuu|크리에이터|유튜버|스트리머|게임|애니|만화|성우|声優|"
                     r"ゲーム|アニメ|游戏|动漫", re.I)
OFFICIAL_RE = re.compile(r"(?<![a-z])official(?![a-z])|공식|公式|官方", re.I)


def judge(name="", bio="", followers=None, handle=""):
    """→ (level, why) · level 'out' | 'maybe' | None"""
    text = " ".join(str(x or "") for x in (name, bio))
    soft = SOFT_RE.search(text)
    hit = STRONG_RE.search(text)
    news = NEWS_RE.search(text)
    f = followers if isinstance(followers, int) else None
    fol = f"팔로워 {f:,}" if f is not None else "팔로워 모름"
    if hit or news:
        w = (hit or news).group(0).strip()
        kind = "연예인 · 유명인" if hit else "뉴스 매체"
        if soft:
            return "maybe", f"{kind} 말 '{w}' + 우리 분야 말 '{soft.group(0).strip()}' · {fol}"
        if f is not None and f >= OUT_FOLLOWERS:
            return "out", f"{kind} 말 '{w}' · {fol}"
        return "maybe", f"{kind} 말 '{w}' · {fol}(10만 미만 · 모름)"
    if (OFFICIAL_RE.search(text) or OFFICIAL_RE.search(str(handle or "").replace("_", " ").replace(".", " "))) and not soft \
            and f is not None and f >= OFFICIAL_FOLLOWERS:
        return "maybe", f"'official · 공식' 계정 · {fol}"
    if not soft and f is not None and f >= HUGE_FOLLOWERS:  # 큰 스타는 소개글에 '배우 · 가수'를 안 쓰는 일이 많음(12/21 therock · selenagomez)
        return "maybe", ("소개글 아직 모름 · " if bio is None else "") + f"{fol}(2천만 이상 · 큰 유명인일 수 있음)"
    return None, ""


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS celeb_log (platform TEXT, handle TEXT, entrance TEXT, level TEXT, why TEXT,
        name TEXT, followers INTEGER, at TEXT, PRIMARY KEY (platform, handle, entrance))""")


def _ig_row(conn, h):
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(suggest_ig)")}
        if not cols:
            return None
        bio = "bio" if "bio" in cols else "NULL"
        return conn.execute(f"SELECT name, {bio}, followers FROM suggest_ig WHERE handle=?", (h,)).fetchone()
    except Exception:  # noqa: BLE001
        return None


def ig_judge(conn, h):
    """suggest_ig 에 이미 있는 이름 · 소개글 · 팔로워로 판정(호출 없음) → (level, why)"""
    r = _ig_row(conn, h)
    if not r:
        return None, ""
    return judge(r[0], r[1], r[2], h)


def check_ig(conn, h, entrance, logf=None):
    """자동 입구에서 부름 → level('out' | 'maybe' | None). 걸리면 장부(celeb_log + 로그 파일)에 남김"""
    h = str(h or "").lstrip("@").lower()
    ensure(conn)
    if conn.execute("SELECT 1 FROM celeb_log WHERE platform='instagram' AND handle=? AND entrance='user_out'", (h,)).fetchone():
        return "out"  # 사용자가 연예인이라 뺀 계정(12/21) — 어느 입구로도 다시 자동으로 안 넣음
    lv, why = ig_judge(conn, h)
    if not lv:
        return None
    r = _ig_row(conn, h) or ("", "", None)
    at = datetime.now(KST).isoformat(timespec="seconds")
    conn.execute("""INSERT INTO celeb_log (platform, handle, entrance, level, why, name, followers, at) VALUES ('instagram',?,?,?,?,?,?,?)
                    ON CONFLICT(platform, handle, entrance) DO UPDATE SET level=excluded.level, why=excluded.why, at=excluded.at""",
                 (h, entrance, lv, why[:200], str(r[0] or "")[:80], r[2] if isinstance(r[2], int) else None, at))
    try:
        LOG.parent.mkdir(exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fp:
            fp.write(f"{at}\t{entrance}\t@{h}\t{'빼기' if lv == 'out' else '의심'}\t{why}\n")
    except OSError:
        pass
    if logf:
        logf(f"  · @{h} {'연예인 · 유명인 → 자동 추가 안 함' if lv == 'out' else '연예인 의심 → 자동 추가 안 함(후보에 표시)'} ({why})")
    return lv


def mark(item_platform, item_id, conn):
    """추천 후보 화면용 {level, why} 또는 None"""
    if item_platform != "instagram":
        return None
    lv, why = ig_judge(conn, str(item_id or "").lstrip("@").lower())
    return {"level": lv, "why": why} if lv else None


def summary(conn):
    """화면 · 보고용: 입구별 빼기 · 의심 수 + 최근 20줄"""
    ensure(conn)
    by = {}
    for ent, lv, n in conn.execute("SELECT entrance, level, COUNT(*) FROM celeb_log GROUP BY entrance, level"):
        by.setdefault(ent, {})[lv] = n
    rows = [dict(zip(("handle", "entrance", "level", "why", "name", "followers", "at"), r)) for r in conn.execute(
        "SELECT handle, entrance, level, why, name, followers, at FROM celeb_log ORDER BY at DESC LIMIT 20")]
    return {"by_entrance": by, "recent": rows}


if __name__ == "__main__":
    import sqlite3
    import sys
    c = sqlite3.connect(HERE / "data" / "tracker.db")
    if sys.argv[1:] == ["scan"]:  # 이미 확인한 Instagram 후보(suggest_ig 'pro')를 다시 판정해 보기만(장부 안 씀)
        n = {"out": 0, "maybe": 0}
        for h, nm, fo in c.execute("SELECT handle, name, followers FROM suggest_ig WHERE kind='pro'"):
            lv, why = ig_judge(c, h)
            if lv:
                n[lv] += 1
                print(f"{lv:5}\t@{h}\t{nm}\t{why}")
        print(n)
    else:
        import json
        print(json.dumps(summary(c), ensure_ascii=False, indent=1))
