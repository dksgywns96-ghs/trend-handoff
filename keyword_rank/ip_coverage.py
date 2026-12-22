"""이주의 IP 표본 점유율 + 외부 통계(Let's Play Index) 대조(사용자 지시 12/14) → data/market/ip_sample.json · 최신 브리프 IP 카드에 ext_* 칸.
- 우리 건수 = 수집한 인기 줄 표본 중 그 IP 이름이 걸린 수(전체 영상 수 아님). 외부 = market_ext/letsplayindex_날짜.json(비서 2 가 읽음).
- 비용 0 · 새 수집 없음. 외부 파일이 없으면 우리 표본 표만 만듦. python3 ip_coverage.py [--push]"""
import json
import sys
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
REPO = Path.home() / "trend-explain-repo"
M = REPO / "data" / "market"


def latest_ext():
    fs = sorted((ROOT / "market_ext").glob("letsplayindex_2*.json"))
    for f in reversed(fs):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d.get("games"), list) and d["games"]:
            return d
    return None


def build():
    import weekly_brief as w
    today = date.today()
    w.sec_ip(today)
    sample = {p: v for p, v in w.IP_STATS.items()}
    out = {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "week_of": today.isoformat(), "sample": sample,
           "note": "건수 = 우리가 모은 인기 줄 표본 중 그 IP 이름이 걸린 수(전체 영상 수 아님)"}
    try:
        out["missed"] = missed(w.ip_finder()[0])
    except Exception:  # noqa: BLE001  놓침 후보는 덤 · 실패해도 나머지는 그대로
        pass
    ext = latest_ext()
    ext_by_ip = {}
    if ext:
        find, _cat = w.ip_finder()
        yt = {t["name"]: t["n"] for t in (sample.get("youtube") or {}).get("table", [])}
        rows = []
        for g in ext["games"]:
            names = find(g.get("name"))
            if not names:
                continue
            ip = names[0]
            e = ext_by_ip.get(ip)
            if e:  # 같은 IP 에 외부 게임이 둘 이상(예: GTA V · GTA VI)이면 합침
                e["ext_name"] += " + " + str(g.get("name"))
                e["ext_videos_7d"] = (e["ext_videos_7d"] or 0) + (g.get("videos_7d") or 0)
                e["ext_views_7d"] = (e["ext_views_7d"] or 0) + (g.get("views_7d") or 0)
                e["coverage"] = round(e["our_n"] / e["ext_videos_7d"], 3) if e["ext_videos_7d"] else None
                continue
            n = yt.get(ip, 0)
            v = g.get("videos_7d")
            ext_by_ip[ip] = {"ip": ip, "ext_name": g.get("name"), "ext_videos_7d": v, "ext_views_7d": g.get("views_7d"),
                             "our_n": n, "coverage": round(n / v, 3) if v else None}
        rows = list(ext_by_ip.values())
        out["ext"] = {"source": "letsplayindex", "date": ext.get("date"), "rows": rows}
        out["_recall"] = recall_ip(ext, find, sample)
    return out, ext_by_ip


def missed(find):
    """B. 놓침 후보(12/21): 영상 AI 설명(video_explain)이 설명한 영상 중, 번역된 제목에는 IP 이름이 없는데 설명 글(what · summary)에는 있는 영상을 IP 별로 셈.
    한계: 제목은 한국어로 옮긴 것이라 원래 제목보다 이름이 덜 보임(위 한계 안에서의 '상한 근처' 숫자) · 설명 글의 오탐도 섞임 → 놓침률이 아니라 '놓침 후보'."""
    try:
        items = json.loads((M / "video_explain.json").read_text(encoding="utf-8")).get("items") or {}
    except (OSError, ValueError):
        return {}
    title, extra, ex = {}, {}, {}
    for v in items.values():
        a = find(v.get("ko_title"))
        for n in a:
            title[n] = title.get(n, 0) + 1
        for n in find(v.get("ko_title"), v.get("what"), v.get("summary")):
            if n not in a:
                extra[n] = extra.get(n, 0) + 1
                ex.setdefault(n, []).append(str(v.get("ko_title") or "")[:40])
    rows = [{"ip": n, "title_hits": title.get(n, 0), "missed_candidates": c, "miss_pct": round(100 * c / (c + title.get(n, 0)), 1),
             "examples": ex[n][:2]} for n, c in sorted(extra.items(), key=lambda kv: -kv[1])[:20]]
    return {"explained_videos": len(items), "rows": rows}


def volume(ext_by_ip):
    """C. data/market/ip_volume.json(12/21): IP · 플랫폼별 {videos_7d, views_7d, prev_videos_7d, prev_views_7d, basis, views_missing}.
    YouTube 에서 LPI 숫자가 있는 IP = basis 'lpi'(플레이 영상 기준 · 지난주 값 없음 · 우리 표본 숫자는 sample_* 로 같이) · 없는 IP · 다른 플랫폼 = 'sample'(수집 표본 기준).
    조회 합 = 표본 영상의 지금 조회수 합(그 주 조회수 증가분이 아님). 못 읽은 조회는 건너뛰고 views_missing 에 건수."""
    import weekly_brief as w
    today = date.today()
    ips = {}
    for plat, v in w.IP_VOL.items():
        hist = None if v["has_prev"] else ((w.jload(w.IPC) or {}).get("weeks") and w.ip_counts_prev(today, plat))
        for name, x in v["ips"].items():
            prev_n = x["prev_videos"] if v["has_prev"] else ((hist or {}).get("counts", {}).get(name))
            row = {"videos_7d": x["videos"], "views_7d": x["views"], "prev_videos_7d": prev_n,
                   "prev_views_7d": x["prev_views"], "basis": "sample", "views_missing": x["views_missing"]}
            e = ext_by_ip.get(name) if plat == "youtube" else None
            if e and e.get("ext_videos_7d") is not None:
                row = {"videos_7d": e["ext_videos_7d"], "views_7d": e["ext_views_7d"], "prev_videos_7d": None, "prev_views_7d": None,
                       "basis": "lpi", "views_missing": 0, "sample_videos_7d": x["videos"], "sample_views_7d": x["views"]}
            ips.setdefault(name, {})[plat] = row
    return {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "week_of": today.isoformat(),
            "basis_note": "basis 'lpi' = Let's Play Index 의 플레이 영상 수 · 조회(그 사이트 DB) · 'sample' = 우리가 모은 표본 영상 수 · 지금 조회수 합. 두 기준을 한 막대에서 섞어 비교하지 마세요.",
            "ips": ips}


def recall_ip(ext, find, sample):
    """놓침 대조(제안 1 · 12/14 승인): 외부(LPI 7일 상위 게임)에 있는데 ① 우리 IP 사전에 없는 것 ② 사전엔 있지만 우리 표본에 0건인 것."""
    yt = {t["name"]: t["n"] for t in (sample.get("youtube") or {}).get("table", [])}
    missing, zero, ok = [], [], 0
    for g in ext["games"]:
        names = find(g.get("name"))
        row = {"name": g.get("name"), "videos_7d": g.get("videos_7d"), "views_7d": g.get("views_7d")}
        if not names:
            missing.append(row)
        elif not yt.get(names[0]):
            zero.append({**row, "ip": names[0]})
        else:
            ok += 1
    n = len(ext["games"])
    return {"version": 1, "updated": datetime.now().isoformat(timespec="minutes"), "source": "letsplayindex", "date": ext.get("date"),
            "kind": "ip", "total": n, "found_in_sample": ok, "recall_pct": round(100 * ok / n, 1) if n else None,
            "not_in_ip_dict": missing, "in_dict_but_zero_in_sample": zero,
            "note": "외부 7일 상위 게임 중 우리 IP 사전에 없는 것 · 사전엔 있지만 우리 YouTube 표본에 0건인 것"}


def patch_brief(ext_by_ip, sample=None, vol=None):
    import weekly_brief as w
    """최신 브리프의 YouTube IP 카드에 ext_* 칸 · 바뀐 상대 경로 목록."""
    fs = sorted(M.glob("brief_2*.json"))
    if not fs:
        return []
    f = fs[-1]
    d = json.loads(f.read_text(encoding="utf-8"))
    n = 0
    try:
        traffic = (json.loads((M / "ip_traffic.json").read_text(encoding="utf-8")) or {}).get("ips") or {}
    except (OSError, ValueError):
        traffic = {}
    for sec in d.get("sections") or []:
        if sec.get("key") == "ip" and vol:  # E. IP 카드에 volume · traffic 칸(없으면 칸 없음 · 12/21)
            for pl in sec.get("platforms") or []:
                for it in pl.get("items") or []:
                    v = ((vol.get("ips") or {}).get(it.get("title")) or {}).get(pl.get("platform"))
                    t = traffic.get(it.get("title")) or {}
                    tr = {k: t[k] for k in ("score", "ratio", "series7", "players_now", "players_game", "views_7d") if t.get(k) is not None}
                    for key, val in (("volume", v), ("traffic", tr or None)):
                        if val and it.get(key) != val:
                            it[key] = val
                            n += 1
                        elif not val and key in it:
                            del it[key]
                            n += 1
        for pl in sec.get("platforms") or []:
            tot = ((sample or {}).get(pl.get("platform")) or {}).get("total")
            for it in pl.get("items") or []:
                if it.get("metric_label") not in ("수집한 인기 영상 중 건수", "수집한 인기 영상 + 추적 계정 업로드 중 건수", "이번 주 영상 · 태그 수"):
                    continue
                want = w.IP_LABEL_YT if pl.get("platform") == "youtube" else w.IP_LABEL
                if it["metric_label"] != want or (tot and it.get("sample_total") != tot):
                    it["metric_label"] = want
                    if tot and isinstance(it.get("metric"), (int, float)):
                        it["sample_total"] = tot
                        it["share"] = round(100 * it["metric"] / tot, 1)
                    n += 1
                e = ext_by_ip.get(it.get("title")) if pl.get("platform") == "youtube" else None
                if e and (it.get("coverage") != e["coverage"] or not it.get("ext_source")):
                    it.update(ext_videos_7d=e["ext_videos_7d"], ext_views_7d=e["ext_views_7d"], coverage=e["coverage"], ext_source="Let's Play Index")
                    n += 1
    if n:
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return [f"data/market/{f.name}"]
    return []


def cx_dirty(rel):
    """저장소에서 아직 커밋 안 된(새 파일 · 바뀐) 파일인가"""
    import subprocess
    r = subprocess.run(["git", "status", "--porcelain", "--", rel], cwd=REPO, capture_output=True, text=True)
    return bool(r.stdout.strip())


def traffic_refresh():
    """위키 트래픽(ip_traffic.py)은 하루 한 번 · 오래 걸려서(네트워크 불안 때) 따로 띄워 두고 다음 회차에 브리프에 붙음."""
    import subprocess
    try:
        upd = json.loads((M / "ip_traffic.json").read_text(encoding="utf-8")).get("updated", "")[:10]
    except (OSError, ValueError):
        upd = ""
    lock = HERE / "history" / "ip_traffic.run.lock"
    if upd == date.today().isoformat():
        return
    if lock.exists() and datetime.now().timestamp() - lock.stat().st_mtime < 3600:
        return
    lock.write_text("run")
    subprocess.Popen(["/bin/sh", "-c", f"cd {HERE} && python3 ip_traffic.py > history/ip_traffic.run.out 2>&1; rm -f {lock}"],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(push=False):
    try:
        traffic_refresh()
    except Exception:  # noqa: BLE001
        pass
    out, ext_by_ip = build()
    rec = out.pop("_recall", None)
    p = M / "ip_sample.json"
    old = {}
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    changed = []
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in out.items() if k != "updated"}:
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        changed.append("data/market/ip_sample.json")
    if rec:
        rp = M / "recall_ip.json"
        try:
            old_r = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old_r = {}
        if {k: v for k, v in old_r.items() if k != "updated"} != {k: v for k, v in rec.items() if k != "updated"}:
            rp.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            changed.append("data/market/recall_ip.json")
    vol = volume(ext_by_ip)
    vp = M / "ip_volume.json"
    try:
        old_v = json.loads(vp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old_v = {}
    if {k: v for k, v in old_v.items() if k != "updated"} != {k: v for k, v in vol.items() if k != "updated"}:
        vp.write_text(json.dumps(vol, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        changed.append("data/market/ip_volume.json")
    if (M / "ip_traffic.json").exists():
        tp = "data/market/ip_traffic.json"
        if tp not in changed and cx_dirty(tp):
            changed.append(tp)
    changed += patch_brief(ext_by_ip, out["sample"], vol)
    if push and changed:
        import china_explain as cx
        lock = cx.lock_wait()
        try:
            cx.git(REPO, "add", "--", *changed)
            cx.git(REPO, "commit", "-q", "-m", "market: 이주의 IP 표본 점유율 · 외부 통계 대조(12-14)\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")
            for _ in range(3):
                cx.git(REPO, "pull", "-q", "--rebase", "--autostash", "origin", "main")
                if cx.git(REPO, "push", "-q", "origin", "main").returncode == 0:
                    break
        finally:
            lock.close()
    return changed, out


if __name__ == "__main__":
    ch, out = run(push="--push" in sys.argv)
    print(ch, {p: v["total"] for p, v in out["sample"].items()}, "ext" in out and len(out["ext"]["rows"]))
