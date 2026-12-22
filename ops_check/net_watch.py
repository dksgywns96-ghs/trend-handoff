#!/usr/bin/env python3
"""맥 인터넷 상태 기록기(총괄 관리 · 2026-12-14 · 사용자 지시 '불안해질 때마다 기록하고 학습').

launchd(com.ghs.net-watch · 60초마다)가 한 번씩 불러요. 한 번에 약 5~15초, 비용 0 · 데이터 몇 KB.
한 줄 = 한 번 잰 값(CSV): 시각, 쓰는 길(와이파이/유선), 공유기 응답 · 8.8.8.8 응답 · 손실 %, 이름 풀기 ms,
  사이트별 연결 ms(없으면 -1): 구글 · 깃허브 · 클라우드플레어 · 메타(graph.facebook) · 계정 추적 사이트.
기록: ops_check/기록/net_log.csv (달이 바뀌면 net_log_YYYY-MM.csv 로 옮겨요). 비밀값 없음.
분석은 net_report.py 가 해요(건강 검진 ⑮ 이 읽어 알려요).
"""
import csv, datetime as dt, re, socket, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "기록" / "net_log.csv"
HOSTS = [("google", "https://www.google.com/generate_204"), ("github", "https://github.com"),
         ("cloudflare", "https://www.cloudflare.com/cdn-cgi/trace"),
         ("meta", "https://graph.facebook.com"), ("tracker", "https://ghs-tracker.pages.dev/")]
FIELDS = ["time", "iface", "gw", "gw_loss", "ping_loss", "ping_ms", "dns_ms"] + [h for h, _ in HOSTS]


def run(cmd, t=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=t).stdout
    except Exception:
        return ""


def route():
    out = run(["route", "-n", "get", "default"], 5)
    gw = (re.search(r"gateway:\s*(\S+)", out) or [None, ""])[1]
    iface = (re.search(r"interface:\s*(\S+)", out) or [None, ""])[1]
    kind = iface
    if iface:
        hw = run(["networksetup", "-listallhardwareports"], 5)
        m = re.search(r"Hardware Port: ([^\n]+)\nDevice: " + re.escape(iface), hw)
        if m:
            kind = f"{m.group(1)}({iface})"
    return kind, gw


def ping(host, n=3):
    out = run(["ping", "-c", str(n), "-t", "6", "-q", host], 15)
    loss = re.search(r"([\d.]+)% packet loss", out)
    avg = re.search(r"= [\d.]+/([\d.]+)/", out)
    return (float(loss.group(1)) if loss else 100.0), (float(avg.group(1)) if avg else -1)


def dns_ms():
    t = time.time()
    try:
        socket.getaddrinfo("www.google.com", 443)
        return round((time.time() - t) * 1000)
    except OSError:
        return -1


def http_ms(url):
    out = run(["curl", "-s", "-o", "/dev/null", "-m", "6", "--connect-timeout", "5", "-w", "%{time_connect}", url], 8)
    try:
        v = float(out)
        return round(v * 1000) if v > 0 else -1
    except ValueError:
        return -1


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now()
    if LOG.exists() and dt.datetime.fromtimestamp(LOG.stat().st_mtime).month != now.month:
        LOG.rename(LOG.with_name(f"net_log_{dt.datetime.fromtimestamp(LOG.stat().st_mtime):%Y-%m}.csv"))
    iface, gw = route()
    gw_loss = ping(gw, 2)[0] if gw else 100.0
    loss, ms = ping("8.8.8.8", 3)
    row = {"time": now.strftime("%Y-%m-%d %H:%M:%S"), "iface": iface, "gw": gw, "gw_loss": gw_loss,
           "ping_loss": loss, "ping_ms": ms, "dns_ms": dns_ms()}
    for h, u in HOSTS:
        row[h] = http_ms(u)
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


if __name__ == "__main__":
    main()
