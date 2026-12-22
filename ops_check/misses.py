#!/usr/bin/env python3
"""건강 검진 ⑨ 놓침률 (총괄 · 2026-12-08 · 조회수 신뢰도 · 비용 0 · API 0)

세 곳이 나눠 세는 '조회수가 높은데 우리 목록에 없는 것'을 한곳에서 봐요.
  ① 대시보드  data/miss_rate.json (dashboard 저장소 · origin/main) — 바깥 순위 합집합 대비 · missing / missing_search
  ② 월별      youtube-monthly 공개판 data/miss_log.json — searchMiss %(검색으로 못 찾고 다른 길로만 들어온 몫)
  ③ 계정 추적 (만들어지면 붙임) — 우리 분야 · 추적/후보에 있나
첫 기록 전(12/9 아침 전)에는 ok '아직 첫 기록 전' 으로 둬요.
"""
import json, subprocess, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONTHLY_URL = "https://dksgywns96-ghs.github.io/youtube-monthly/data/miss_log.json"
NAME = "⑨ 놓침률"


def _git_json(path):
    try:
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], capture_output=True, timeout=40)
        r = subprocess.run(["git", "-C", str(ROOT), "show", f"origin/main:{path}"], capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def _url_json(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def check(add, ideas, now):
    stale = (now - timedelta(days=2)).strftime("%Y-%m-%d")

    # ① 대시보드
    d = _git_json("data/miss_rate.json")
    rows = (d or {}).get("rows") or []
    if not rows:
        add("ok", f"{NAME} · 대시보드 쇼츠", "아직 첫 기록 전(수집 09:15 부터)")
    else:
        last = max(r.get("date", "") for r in rows)
        allday = [r for r in rows if r.get("date") == last]
        day = [r for r in allday if (r.get("platform") or "youtube") == "youtube"]
        tt = [r for r in allday if r.get("platform") == "tiktok"]
        if tt:
            t = tt[0]
            add("ok", f"{NAME} · 대시보드 TikTok(참고)", f"{last} · 바깥 위 {t.get('outside_top')} 중 우리 목록에 없음 {t.get('missing')}(2주마다 받는 explore 목록이라 구조상 큼 · 다시 읽기 붙으면 바뀜)")
        miss = sum(int(r.get("missing") or 0) for r in day)
        gap = sum(int(r.get("missing_search") or 0) for r in day)
        other = sum(int(r.get("missing_other_lang") or 0) for r in day)
        if last < stale:
            add("warn", f"{NAME} · 대시보드 쇼츠", f"기록이 {last} 에서 멈춤 → 대시보드")
        else:
            lvl = "warn" if miss >= 3 else "ok"
            add(lvl, f"{NAME} · 대시보드 YouTube 쇼츠", f"{last} · 놓침 {miss} · 예전 방식 빈틈(후보 모으기가 메움) {gap} · 다른 말 {other}")
            if miss:
                ex = [x for r in day if r.get("missing") for x in (r.get("examples") or [])][:3]
                ideas.append(("대시보드", "놓침", f"{last} 그 나라 말 쇼츠 {miss}개가 바깥 순위엔 있는데 우리 목록에 없음(예: {', '.join(ex)})"))

    # ② 월별
    m = _url_json(MONTHLY_URL)
    mrows = (m or {}).get("rows") or []
    if not mrows:
        add("ok", f"{NAME} · 월별 TOP 100", "아직 첫 기록 전(빌드 08:50 부터)")
    else:
        def _d(r):
            return str(r.get("at") or "")[:10]
        last = max(_d(r) for r in mrows)
        day = [r for r in mrows if _d(r) == last]
        if last < stale:
            add("warn", f"{NAME} · 월별 TOP 100", f"기록이 {last} 에서 멈춤 → 월별")
        else:
            hi = []
            for r in day:
                try:
                    v = float(r.get("searchMiss") or 0)
                except Exception:
                    v = 0
                if v > 10:
                    hi.append((r.get("key") or r.get("list") or r.get("tab") or "?", v))
            worst = max((float(r.get("searchMiss") or 0) for r in day), default=0)
            add("ok", f"{NAME} · 월별 TOP 100", f"{last} · 목록 {len(day)}개 · 검색 밖에서만 들어온 몫 최대 {worst:.0f}%"
                + (" · 일부만 있음" if any(r.get("partial") for r in day) else ""))
            if hi:
                ideas.append(("월별", "놓침", "검색으로 못 찾은 몫이 10% 넘는 목록: " + ", ".join(f"{k} {v:.0f}%" for k, v in hi[:4]) + " → 그 탭만 후보 늘리기(제안 5) 검토"))

    # ③ 키워드 출처 장부(data/market/sources_status.json) — 키워드 해시태그 빠진 나라 · 빌리 outside · 출처별 오늘 상태
    s = _git_json("data/market/sources_status.json")
    if not s:
        add("warn", f"{NAME} · 출처 장부", "sources_status.json 을 못 읽음 → 키워드")
    else:
        kw = s.get("keyword") or {}
        mk = kw.get("missing") or []
        add("warn" if mk else "ok", f"{NAME} · 키워드 해시태그 나라", ("빠진 나라 " + ", ".join(map(str, mk)) + " → 키워드") if mk else "5개국 모두 들어옴")
        srcs = s.get("sources") if isinstance(s.get("sources"), (list, dict)) else None
        late = []
        if isinstance(srcs, dict):
            srcs = [dict(v, name=k) for k, v in srcs.items() if isinstance(v, dict)]
        for v in srcs or []:
            st = str(v.get("status") or v.get("today") or "")
            if st and st not in ("ok", "not_due", "pending"):
                late.append(f"{v.get('name') or v.get('source') or '?'}({st})")
        if late:
            add("warn", f"{NAME} · 출처 장부", "오늘 상태가 이상한 출처: " + ", ".join(late[:5]))

    # ④ 계정 추적 분야 놓침률(account_tracker/data/field_miss.json · 맥 파일 · 우리 분야 기준)
    try:
        fm = json.loads((ROOT / "account_tracker/data/field_miss.json").read_text(encoding="utf-8"))
        t = fm.get("total") or {}
        at = str(fm.get("at") or "")[:10]
        if at and at < stale:
            add("warn", f"{NAME} · 우리 분야(계정 추적)", f"기록이 {at} 에서 멈춤 → 계정 추적")
        else:
            add("ok", f"{NAME} · 우리 분야(계정 추적)", f"{at} · 우리 분야 {t.get('in_field')} 중 추적 {t.get('tracked')} · 후보 {t.get('candidate')} · 놓침 {t.get('missed')}({(t.get('miss_rate') or 0):.0%})")
            if (t.get("in_field") or 0) >= 10 and (t.get("miss_rate") or 0) > 0.5:
                ideas.append(("계정 추적", "분야 놓침", f"우리 분야 인기 영상의 {(t.get('miss_rate') or 0):.0%} 가 추적 · 후보 밖 → missed_top 채널이 후보로 잘 넘어가는지 확인"))
    except FileNotFoundError:
        add("ok", f"{NAME} · 우리 분야(계정 추적)", "아직 첫 기록 전")
    except Exception as e:
        add("warn", f"{NAME} · 우리 분야(계정 추적)", f"읽기 실패({type(e).__name__})")

    # ⑤ 주간 바깥 대조 보고(월요일 첫 검진에 한 번)
    if now.weekday() == 0:
        try:
            p = weekly(now, ideas)
            if p:
                add("ok", f"{NAME} · 주간 바깥 대조 보고", f"새로 씀: 기록/{p.name}")
        except Exception as e:
            add("warn", f"{NAME} · 주간 바깥 대조 보고", f"쓰기 실패({type(e).__name__})")


# ───────────── 주간 바깥 대조 보고(12/8 · 사용자 지시 '바깥 순위 사이트와 주기적으로 점검하는 시스템') ─────────────
# 건강 검진이 하루 3번 도는데, 월요일 첫 검진(또는 그 주 보고가 아직 없을 때) 한 번만 보고 파일을 써요.
# 새 예약 작업 없음 · API 0. 보고: ops_check/기록/바깥대조_주간_YYYY-MM-DD.md → 🩺 검사 직원 · 총괄이 읽고 세션 일감으로.
def _git_ls(prefix):
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "--name-only", "origin/main", prefix], capture_output=True, text=True, timeout=20)
        return r.stdout.split()
    except Exception:
        return []


def weekly(now, ideas, force=False):
    out_dir = Path(__file__).resolve().parent / "기록"
    monday = (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")
    path = out_dir / f"바깥대조_주간_{monday}.md"
    if path.exists() and not force:
        return None
    since = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    L = [f"# 바깥 순위 대조 · 주간 보고 ({since} ~ {now:%Y-%m-%d})", "",
         "> 바깥 순위 사이트(vosscore · buzzlytics · chartslist · Spytrend · HypeAuditor · tophub)와 우리 목록을 견줘요. 비용 0 · API 0 · 건강 검진 ⑨ 가 월요일에 한 번 씀.", ""]

    # 1) 대시보드 놓침률(나라 · 플랫폼별 7일)
    d = _git_json("data/miss_rate.json") or {}
    rows = [r for r in d.get("rows") or [] if r.get("date", "") >= since]
    L.append("## 1. 큰데 우리 목록에 없는 영상(대시보드 miss_rate)")
    if not rows:
        L.append("- 아직 기록 없음")
    else:
        agg = {}
        for r in rows:
            k = (r.get("platform") or "youtube", r.get("country") or "?")
            a = agg.setdefault(k, {"days": set(), "missing": 0, "gap": 0, "other": 0})
            a["days"].add(r.get("date")); a["missing"] += int(r.get("missing") or 0)
            a["gap"] += int(r.get("missing_search") or 0); a["other"] += int(r.get("missing_other_lang") or 0)
        L.append("| 플랫폼 · 나라 | 날 수 | 놓침 합 | 예전 방식 빈틈(메움) | 다른 말 |")
        L.append("|---|---|---|---|---|")
        for (p, c), a in sorted(agg.items()):
            L.append(f"| {p} · {c} | {len(a['days'])} | {a['missing']} | {a['gap']} | {a['other']} |")
            if p == "youtube" and a["missing"] >= 3:
                ideas.append(("대시보드", "주간 놓침", f"{c} 쇼츠가 한 주에 {a['missing']}번 놓침 → 후보 · 검색 시각 점검"))
        oth = {c: a["other"] for (p, c), a in agg.items() if p == "youtube" and a["other"]}
        if sum(oth.values()) >= 7:
            ideas.append(("총괄", "사용자 질문 재료", f"다른 말(5개국 밖) 큰 쇼츠가 한 주 {sum(oth.values())}개 → 인도 등 나라 추가 여부를 숫자로 물을 때"))
    L.append("")

    # 2) 월별 TOP 100 검색 밖 몫
    m = _url_json(MONTHLY_URL) or {}
    mrows = [r for r in m.get("rows") or [] if str(r.get("at") or "")[:10] >= since]
    L.append("## 2. 월별 TOP 100 · 검색으로 못 찾은 몫(searchMiss)")
    if not mrows:
        L.append("- 아직 기록 없음")
    else:
        by = {}
        for r in mrows:
            k = r.get("key") or r.get("list") or r.get("tab") or "?"
            try:
                by.setdefault(k, []).append(float(r.get("searchMiss") or 0))
            except Exception:
                pass
        for k, vs in sorted(by.items(), key=lambda x: -max(x[1])):
            L.append(f"- {k}: 평균 {sum(vs)/len(vs):.0f}% · 최대 {max(vs):.0f}% ({len(vs)}번)")
        hi = [k for k, vs in by.items() if sum(vs) / len(vs) > 10]
        if hi:
            ideas.append(("월별", "주간 놓침", "한 주 평균 searchMiss 10% 넘는 목록: " + ", ".join(hi[:5]) + " → 그 탭만 후보 늘리기(제안 5) 사용자 질문 재료"))
    L.append("")

    # 3) 같은 영상 값 차이(키워드 views_check · 대시보드 yt_reread)
    L.append("## 3. 같은 영상 · 출처끼리 값 차이")
    tot = {}
    for f in _git_ls("data/market/"):
        n = f.rsplit("/", 1)[-1]
        if n.startswith("views_check_") and n[12:22] >= since:
            v = _git_json(f) or {}
            for p, s in (v.get("summary") or {}).items():
                t = tot.setdefault(p, {"videos": 0, "flag": 0, "reversed": 0, "same": []})
                t["videos"] += int(s.get("videos") or 0); t["flag"] += int(s.get("flag") or 0); t["reversed"] += int(s.get("reversed") or 0)
                if s.get("same_time_median_diff_pct") is not None:
                    t["same"].append(float(s["same_time_median_diff_pct"]))
    if not tot:
        L.append("- views_check 없음")
    for p, t in sorted(tot.items()):
        same = f"{sorted(t['same'])[len(t['same'])//2]:.1f}%" if t["same"] else "—"
        L.append(f"- {p}: 견준 영상 {t['videos']} · 같은 때 차이 중앙 {same} · 20% 넘음 {t['flag']} · 거꾸로(reversed) {t['reversed']}")
        if t["flag"] >= 3:
            ideas.append(("키워드", "값 어긋남", f"{p} 같은 때인데 20% 넘게 다른 영상 {t['flag']}개 → 어느 출처가 틀렸는지 확인"))
    rr = _git_json("data/yt_reread.json") or {}
    for src, s in (rr.get("summary") or {}).items():
        L.append(f"- 바깥 {src}: 지금 다시 잰 값보다 중앙 {s.get('gap_pct_median')}% 낮음(늦음) · {s.get('n')}개")
    L.append("")

    # 4) 출처 장부(빠진 날 · 늦음)
    st = _git_json("data/market/sources_status.json") or {}
    L.append("## 4. 출처별 '언제 기준' · 빠진 날(키워드 sources_status)")
    for name, v in sorted((st.get("sources") or {}).items()):
        if not isinstance(v, dict):
            continue
        miss = v.get("missing_days") or v.get("missed") or []
        L.append(f"- {name}: 읽은 시각 {v.get('read_at') or '—'} · 기준일 {v.get('data_through') or '—'} · 개수 {v.get('count')}"
                 + (f" · 빠진 날 {len(miss)}" if miss else "") + (f" · same_as {v.get('same_as')}" if v.get("same_as") else "")
                 + (f" · 순위 밖 큰 영상 {v.get('outside')}" if v.get("outside") else ""))
    kw = (st.get("keyword") or {}).get("missing") or []
    if kw:
        L.append(f"- 키워드 해시태그 빠진 나라: {', '.join(kw)}")
    L += ["", "## 총괄이 할 일", "- 위 숫자로 세션 일감을 고르고, 사용자 질문(정오 검색 · 나라 추가 · 월별 후보 500)은 2주 치가 모이면 숫자와 함께 물어요."]
    out_dir.mkdir(exist_ok=True)
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path
