"""자동 학습(2026-12-21 · 총괄 · 사용자 지시 '내가 확인하지 않아도 시스템이 목록에 자동으로 넣는 채널을 자동으로 학습')

- 대상(자동 출처 · 모두 이미 정해진 하루 추가 상한 안에서 들어온 곳):
  ① 추천 후보 7일 시험(suggest.trial · suggest_state) — 시험 통과는 suggest.trial 이 판정, 여기서는 통과한 뒤 매일 다시 봄
  ② 더블 체크 놓친 영상 자동 추가(missed_fill · dc_accounts in · keep)
  ③ 놓친 IP 창작자(recall_ip · data/recall_ip_channels.json)
  (비슷한 영상 추천에서 2번 이상 맞은 계정은 tracker_similar 후보 파일 → ① 길로 들어와요)
- 성과 판정(호출 0 · 화면 자료 report.json 의 채널 줄만 봄):
  · 자동 학습 몫을 뺀 취향으로 매긴 ★(stars_base · 자기 참조 막기 — 통과한 곳의 태그가 자기 점수를 올리지 않게)
  · 광고 추정(ad_suspect) 영상은 빼고 셈 · 우리 팀 · 어린이용 채널은 대상 아님
  · 통과: 넣은 지 MIN_DAYS 일 · 영상 MIN_N 개 이상 · (★ 평균 ≥ PASS_STAR 또는 🎯2 영상 ≥ 1)
    → learn_log 한 줄(state done · via auto) → 취향에 ×1 · 학습 태그 전체의 30% 까지(taste.AUTO_MAX_SHARE) · 계정 몫 없음
  · 멈춤: 통과했던 곳이 ★ 평균 < STOP_STAR 이고 🎯2 0 → learn_log auto_out(취향에서 빠짐 · 목록에서 빼는 건 각 출처 규칙 그대로)
- 하루 새 통과 PASS_PER_DAY 곳까지. 사람이 직접 학습시킨 곳은 사람 몫(×3)이 우선이라 자동 줄을 만들지 않아요.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
RECALL_F = HERE / "data" / "recall_ip_channels.json"
MIN_DAYS = 7
MIN_N = 5
PASS_STAR = 1.5
STOP_STAR = 1.2
PASS_PER_DAY = 10
SRC_KO = {"trial": "추천 후보 7일 시험", "double_check": "더블 체크 놓친 영상", "recall_ip": "놓친 IP 창작자"}


def now():
    return datetime.now(KST)


def _rows(conn, sql, args=()):
    try:
        return conn.execute(sql, args).fetchall()
    except Exception:  # 표가 아직 없음
        return []


def sources_map(conn):
    """{(platform, key 소문자): (출처, 넣은 시각 ISO)} — 자동 출처 전부"""
    out = {}
    for p, k, st, at in _rows(conn, "SELECT platform, id, state, at FROM suggest_state WHERE state IN ('trial','trial_keep')"):
        out[(p, str(k).lstrip("@").lower())] = ("trial", str(at or ""), st)
    for p, k, st, at in _rows(conn, "SELECT platform, key, state, added_at FROM dc_accounts WHERE state IN ('in','keep')"):
        out.setdefault((p, str(k).lstrip("@").lower()), ("double_check", str(at or ""), st))
    try:
        d = json.loads(RECALL_F.read_text(encoding="utf-8"))
        at = str(d.get("added") or "2026-12-14")
        for x in d.get("items") or []:
            if isinstance(x, dict) and x.get("channel_id"):
                out.setdefault(("youtube", str(x["channel_id"]).lower()), ("recall_ip", at, "in"))
    except Exception:
        pass
    return out


def auto_keys(conn):
    """stars_base 를 매길 채널 열쇠 {(platform, key 소문자)} — 자동 출처 + 이미 자동 학습 중인 곳"""
    keys = set(sources_map(conn))
    keys |= {(p, str(k).lower()) for p, k in _rows(conn, "SELECT platform, key FROM learn_log WHERE via='auto' AND key IS NOT NULL")}
    return keys


def _ckey(c):
    p = c.get("platform") or "youtube"
    k = c.get("id") if p == "youtube" else str(c.get("handle") or "").lstrip("@")
    return p, str(k or "").lower()


def perf(c):
    """채널 줄 → (★ 평균 · 🎯2 영상 수 · 영상 수) — 광고 추정 빼고 · stars_base(자동 몫 뺀 취향) 먼저"""
    vs = [v for v in (c.get("videos") or []) if not v.get("ad_suspect")]
    if not vs:
        return 0.0, 0, 0
    st = sum((v.get("stars_base") if v.get("stars_base") is not None else v.get("stars")) or 0 for v in vs) / len(vs)
    lv2 = sum(1 for v in vs if (v.get("like_us_lv") or 0) >= 2)
    return round(st, 2), lv2, len(vs)


def _learn_row(conn, p, key):
    r = conn.execute("SELECT id, state FROM learn_log WHERE platform=? AND key=? AND via='auto' ORDER BY id DESC LIMIT 1", (p, key)).fetchone()
    return r


def judge(conn, report, log=lambda s: None):
    """하루 한 번(08:45 회차 trial_step 끝) → {"pass": [...], "stop": [...], "wait": n}"""
    import learnlog
    import suggest
    learnlog.ensure(conn)
    out = {"pass": [], "stop": [], "wait": 0}
    src = sources_map(conn)
    human = learnlog.learned(conn)
    chans = {}
    for c in (report or {}).get("channels") or []:
        chans[_ckey(c)] = c
    cut = (now() - timedelta(days=MIN_DAYS)).isoformat(timespec="seconds")
    day = now().strftime("%Y-%m-%d")
    passed_today = conn.execute("SELECT COUNT(*) FROM learn_log WHERE via='auto' AND state='done' AND substr(done_at,1,10)=? "
                                "AND msg LIKE '자동 학습%'", (day,)).fetchone()[0]
    # 지금 자동 학습 중인 곳(통과한 곳) 다시 보기 — 출처가 사라졌어도(목록에서 빠짐) 계속 봄
    learning = {(p, str(k).lower()) for p, k in _rows(conn, "SELECT platform, key FROM learn_log WHERE via='auto' AND state='done'")}
    for (p, key) in sorted(set(src) | learning):
        if key in human.get(p, set()):
            continue  # 사람이 직접 학습시킨 곳 → 사람 몫(×3)
        c = chans.get((p, key))
        if c is None or c.get("own") or c.get("kids"):
            continue
        st, lv2, n = perf(c)
        row = _learn_row(conn, p, key)
        on = bool(row and row[1] == "done")
        how = SRC_KO.get((src.get((p, key)) or ("",))[0], "자동 추가")
        if on:
            if n >= MIN_N and st < STOP_STAR and not lv2:
                learnlog.finish(conn, row[0], "auto_out", f"자동 학습 멈춤 · {how} · ★ {st:.1f} · 🎯2 0")
                out["stop"].append(f"{p}:{key}")
            continue
        s0 = src.get((p, key))
        if not s0:
            continue
        kind, at, sst = s0
        if kind == "trial" and sst != "trial_keep":
            continue  # 7일 시험 중 → suggest.trial 이 판정
        if at > cut or n < MIN_N:
            out["wait"] += 1
            continue
        if not (st >= PASS_STAR or lv2):
            continue
        if passed_today >= PASS_PER_DAY:
            out["wait"] += 1
            continue
        msg = f"자동 학습 · {how} 통과 · ★ {st:.1f} · 🎯2 {lv2}"
        if row:
            learnlog.finish(conn, row[0], "done", msg)
        else:
            lid = learnlog.start(conn, p, suggest.canon_url(p, key), key, state="done", msg=msg,
                                 name=c.get("title") or c.get("name"), via="auto")
            learnlog.finish(conn, lid, "done", msg, c.get("title") or c.get("name"), key)
        passed_today += 1
        out["pass"].append(f"{p}:{key}")
    conn.commit()
    if out["pass"] or out["stop"]:
        log(f"  · 자동 학습: 새로 통과 {len(out['pass'])}곳 · 멈춤 {len(out['stop'])}곳 · 기다림 {out['wait']}곳")
    return out


def summary(conn, prof=None):
    """화면 · 주간 브리프용 한 묶음: 지금 자동 학습 중 · 7일 시험 중 · 지난 7일 통과 · 탈락 · 취향 몫(%)"""
    since = (now() - timedelta(days=7)).strftime("%Y-%m-%d")
    one = lambda sql, a=(): (_rows(conn, sql, a) or [[0]])[0][0] or 0  # noqa: E731
    s = {
        "learning": one("SELECT COUNT(DISTINCT platform || key) FROM learn_log WHERE via='auto' AND state='done'"),
        "trial": one("SELECT COUNT(*) FROM suggest_state WHERE state='trial'"),
        "week": {
            "added": one("SELECT COUNT(*) FROM trial_log WHERE kind='add' AND date>=?", (since,)),
            "pass": one("SELECT COUNT(*) FROM learn_log WHERE via='auto' AND state='done' AND substr(done_at,1,10)>=?", (since,)),
            "out": one("SELECT COUNT(*) FROM learn_log WHERE via='auto' AND state IN ('trial_out','auto_out') AND substr(done_at,1,10)>=?", (since,)),
            # 되살린 취향 검색(12/21 · search_one)의 효과: 찾은 후보 채널 · 그중 시험에 들어간 곳 · 통과한 곳(넣은 날 상관없이 지금 통과 상태)
            "search_cands": one("SELECT COALESCE(SUM(n), 0) FROM suggest_search WHERE date>=?", (since,)),
            "search_in": one("SELECT COUNT(*) FROM trial_log WHERE kind='src_search' AND date>=?", (since,)),
            "search_pass": one("SELECT COUNT(*) FROM suggest_state s JOIN trial_log t ON t.platform=s.platform AND t.id=s.id AND t.kind='src_search' "
                               "WHERE s.state='trial_keep'"),
        },
        "rule": "자동 출처(7일 시험 · 더블 체크 · 놓친 IP) 중 성과(★ 평균 1.5↑ 또는 🎯2 영상 1↑ · 자동 몫 뺀 취향으로 · 광고 빼고) 통과 → 취향 ×1 · 학습 태그의 30% 까지",
    }
    if prof:
        s["share"] = (prof.get("sources") or {}).get("auto_share")
    return s
