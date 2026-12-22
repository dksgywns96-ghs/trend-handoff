"""배포 뒤 그림 확인(2026-12-08 · 총괄 지시 · daily.yml '그림 확인' 단계).

이번 빌드가 가리키는 우리 그림 파일(build.py 가 남긴 .deploy_imgs.json · thumbs · covers · brief_thumbs)을
탭마다 최대 15개씩 실제 주소에서 HEAD 로 받아 보고 data/deploy_check.json 에 남겨요.
  {at, checked, failed:[{tab, path(data/market/ 뒤만), code}]}
비공개 경로(ACCESS_PATH)는 파일 · 로그에 쓰지 않아요(실패해도 상태 숫자 · 종류만 출력).
총괄 ops_check/thumbs.py 가 이 파일을 읽어요. 이 단계가 실패해도 배포는 그대로예요.
"""
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = os.environ.get("CHECK_SITE", "https://ghscontents.pages.dev")
PER_TAB = 15


def pick(paths, n):
    """앞 · 가운데 · 뒤가 고르게 섞이도록 n개."""
    if len(paths) <= n:
        return paths
    step = len(paths) / n
    return [paths[int(i * step)] for i in range(n)]


def head(url):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "trend-dashboard-deploy-check"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            ctype = r.headers.get("content-type", "")
            # Pages 는 없는 파일에 200 + html(첫 화면)을 줄 수 있어서 그림 종류인지도 봐요
            return r.status if ctype.startswith("image/") else f"{r.status} {ctype.split(';')[0] or 'no-type'}"
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:  # 주소가 나오지 않게 종류만
        return type(e).__name__


def main():
    access = os.environ.get("ACCESS_PATH", "").strip("/")
    refs_file = ROOT / ".deploy_imgs.json"
    if not access or not refs_file.exists():
        print("그림 확인 건너뜀(비공개 경로 또는 그림 목록 없음)")
        return 0
    refs = json.loads(refs_file.read_text(encoding="utf-8"))
    time.sleep(int(os.environ.get("CHECK_WAIT", "20")))  # 배포 직후 퍼지는 시간
    checked, failed = 0, []
    for tab in sorted(refs):
        for p in pick(sorted(refs[tab]), PER_TAB):
            code = head(f"{SITE}/{access}/data/market/{p}")
            checked += 1
            if code != 200:
                failed.append({"tab": tab, "path": p, "code": code})
    out = {"at": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"), "checked": checked, "failed": failed}
    (ROOT / "data" / "deploy_check.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"그림 확인: {checked}개 중 실패 {len(failed)}개")
    for f in failed[:20]:
        print(f"  ::warning::그림 못 받음 · {f['tab']} · {f['path']} · {f['code']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
