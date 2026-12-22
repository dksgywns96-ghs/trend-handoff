#!/usr/bin/env python3
"""net_watch 기록(net_log*.csv)을 읽어 인터넷이 불안했던 때를 '사건'으로 묶고 까닭 후보와 해결 방안을 써요.

  python3 -B ops_check/net_report.py            # 기록/net_분석.md + net_summary.json 갱신 · 요약 한 줄 출력
까닭 가르는 법(규칙):
  · 공유기(gw)까지 손실 큼            → 와이파이 · 공유기 쪽(거리 · 채널 혼잡 · 전원 · 절전)
  · 공유기는 멀쩡 · 8.8.8.8 손실 큼  → 통신사 · 모뎀 · 회선 쪽
  · 핑은 되는데 이름 풀기 느림/실패   → DNS 문제(1.1.1.1 · 8.8.8.8 로 바꾸기)
  · 한 사이트만 실패(예: Meta)        → 그 사이트 쪽/경로 문제(내 인터넷 아님)
  · 쓰는 길이 바뀜(와이파이↔유선 등)  → 연결 전환 순간
"""
import csv, datetime as dt, json, collections
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOGDIR = ROOT / "기록"
SITES = ["google", "github", "cloudflare", "meta", "tracker"]


def load():
    rows = []
    for p in sorted(LOGDIR.glob("net_log*.csv")):
        with p.open() as f:
            for r in csv.DictReader(f):
                try:
                    r["t"] = dt.datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%S")
                    for k in ("gw_loss", "ping_loss", "ping_ms", "dns_ms") + tuple(SITES):
                        r[k] = float(r[k])
                    rows.append(r)
                except Exception:
                    pass
    rows.sort(key=lambda r: r["t"])
    return rows


def bad(r):
    fails = sum(1 for s in SITES if r[s] < 0)
    return r["ping_loss"] >= 30 or r["gw_loss"] >= 30 or fails >= 3


def classify(ep):
    gw = sum(r["gw_loss"] for r in ep) / len(ep)
    up = sum(r["ping_loss"] for r in ep) / len(ep)
    dns = sum(1 for r in ep if r["dns_ms"] < 0 or r["dns_ms"] > 1500) / len(ep)
    if gw >= 30:
        return "공유기·와이파이 쪽(공유기까지도 손실)"
    if up >= 30 and gw < 30:
        return "통신사·모뎀·회선 쪽(공유기는 멀쩡, 바깥이 손실)"
    if dns >= 0.5:
        return "DNS(이름 풀기) 문제"
    return "일부 사이트만 느림/실패"


def main():
    rows = load()
    if not rows:
        print("net: 기록 없음")
        return
    eps, cur = [], []
    for r in rows:
        if bad(r):
            if cur and (r["t"] - cur[-1]["t"]).total_seconds() > 240:
                eps.append(cur)
                cur = []
            cur.append(r)
    if cur:
        eps.append(cur)
    eps = [e for e in eps if len(e) >= 2]
    span_h = max((rows[-1]["t"] - rows[0]["t"]).total_seconds() / 3600, 0.01)
    bad_min = sum(max(1, round((e[-1]["t"] - e[0]["t"]).total_seconds() / 60) + 1) for e in eps)
    hours = collections.Counter(e[0]["t"].hour for e in eps)
    wdays = collections.Counter("월화수목금토일"[e[0]["t"].weekday()] for e in eps)
    kinds = collections.Counter(classify(e) for e in eps)
    only_site = collections.Counter()
    for r in rows:
        if r["ping_loss"] < 30 and r["gw_loss"] < 30:
            for s in SITES:
                if r[s] < 0:
                    only_site[s] += 1
    ifaces = collections.Counter(r["iface"] for r in rows)
    sw = sum(1 for a, b in zip(rows, rows[1:]) if a["iface"] != b["iface"])
    last = rows[-1]
    L = [f"# 인터넷 불안 기록 분석 ({dt.datetime.now():%Y-%m-%d %H:%M} · 기록 {len(rows)}번 · {span_h:.1f}시간)", ""]
    L.append(f"- 불안했던 사건 **{len(eps)}번** · 합계 약 **{bad_min}분** ({100*bad_min/max(span_h*60,1):.1f}%)")
    if eps:
        lg = max(eps, key=len)
        L.append(f"- 가장 길었던 것: {lg[0]['t']:%m/%d %H:%M} 부터 약 {round((lg[-1]['t']-lg[0]['t']).total_seconds()/60)+1}분")
        L.append("- 까닭 후보: " + " · ".join(f"{k} {v}번" for k, v in kinds.most_common()))
        L.append("- 시간대: " + " · ".join(f"{h}시 {c}번" for h, c in sorted(hours.items())))
        L.append("- 요일: " + " · ".join(f"{d} {c}" for d, c in wdays.most_common()))
    if only_site:
        L.append("- 인터넷은 되는데 이 사이트만 안 열린 횟수: " + " · ".join(f"{s} {c}" for s, c in only_site.most_common()))
    L.append("- 쓰는 길: " + " · ".join(f"{k} {v}" for k, v in ifaces.most_common()) + f" · 길 바뀜 {sw}번")
    L += ["", "## 최근 사건(최대 10개)", "", "| 시작 | 길이 | 평균 손실(공유기/바깥) | 판정 |", "|---|---|---|---|"]
    for e in eps[-10:]:
        L.append(f"| {e[0]['t']:%m/%d %H:%M} | {round((e[-1]['t']-e[0]['t']).total_seconds()/60)+1}분 | "
                 f"{sum(r['gw_loss'] for r in e)/len(e):.0f}% / {sum(r['ping_loss'] for r in e)/len(e):.0f}% | {classify(e)} |")
    L += ["", "## 해결 방안(까닭에 따라)", ""]
    top = kinds.most_common(1)[0][0] if kinds else ""
    tips = {
        "공유기": ["맥을 공유기 가까이 · 5GHz 채널 바꾸기 · 공유기 재부팅 예약 · 가능하면 **유선(랜 어댑터)** 으로 — 맥 서버(다운로더 · 계정 추적)는 유선이 가장 안정적이에요."],
        "통신사": ["모뎀 · 공유기 재부팅 후에도 반복되면 통신사 고객센터에 '날짜 · 시간대별 패킷 손실 기록'을 보여 주고 회선 점검 요청."],
        "DNS": ["맥 DNS 를 1.1.1.1 · 8.8.8.8 로 바꾸기(시스템 설정 → 네트워크 → DNS)."],
        "일부": ["그 사이트 쪽 문제면 기다리고, 우리 수집은 재시도(규칙 9 · catchup 15분)로 처리돼요."],
    }
    for k, v in tips.items():
        if k in top:
            L += [f"- **가장 많은 까닭이 '{top}'** → " + v[0]]
    if not eps:
        L.append("- 아직 불안한 때가 기록되지 않았어요. 기록이 쌓이면 판정해요.")
    L += ["- 공통: 맥이 잠자기에서 깰 때 잠깐 끊기는 건 정상이에요(깨우기 08:35 · 12:55 직후는 사건으로 세지 않고 시각만 봐요).",
          "- 수집 작업은 끊김에 대비해 이미 15분마다 다시 시도해요(catchup). 끊김이 길면 그 시간만큼 늦게 올라와요."]
    (LOGDIR / "net_분석.md").write_text("\n".join(L) + "\n")
    (LOGDIR / "net_summary.json").write_text(json.dumps({
        "at": dt.datetime.now().isoformat(timespec="minutes"), "n": len(rows), "events": len(eps), "bad_min": bad_min,
        "pct": round(100 * bad_min / max(span_h * 60, 1), 1), "top_cause": top,
        "now_bad": bad(last), "last": last["time"], "last_ping_loss": last["ping_loss"]}, ensure_ascii=False))
    print(f"net: {len(rows)}번 기록 · 불안 {len(eps)}번 · {bad_min}분 · 지금 {'⚠️ 불안' if bad(last) else '정상'}")


if __name__ == "__main__":
    main()
