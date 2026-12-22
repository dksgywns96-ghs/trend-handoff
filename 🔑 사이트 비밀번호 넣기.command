#!/bin/bash
# 대시보드를 이 맥에서 배포할 때 쓰는 사이트 비밀번호를 .env 에 넣어요. 값은 화면 · 로그에 찍지 않아요.
cd "$(dirname "$0")" || exit 1
/usr/bin/python3 - <<'PY'
import os, subprocess, sys, tempfile

def ask(msg):
    r = subprocess.run(['osascript', '-e',
        'text returned of (display dialog "%s" default answer "" with hidden answer with title "트렌드 사이트")' % msg],
        capture_output=True, text=True)
    if r.returncode != 0:
        print('취소했어요. 바뀐 것은 없어요.'); sys.exit(0)
    return r.stdout.rstrip('\n')

a = ask('사이트를 열 때 쓰는 비밀번호를 넣어 주세요')
b = ask('한 번 더 넣어 주세요')
if not a or a != b:
    subprocess.run(['osascript', '-e', 'display alert "두 번 넣은 값이 달라요. 파일을 다시 열어 주세요."'], capture_output=True)
    print('두 값이 달라요. 바뀐 것은 없어요.'); sys.exit(1)

lines = open('.env', encoding='utf-8').read().splitlines() if os.path.exists('.env') else []
lines = [l for l in lines if not l.startswith('SITE_PASSWORD=')] + ['SITE_PASSWORD=' + a]
fd, tmp = tempfile.mkstemp(dir='.', prefix='.env.tmp.')
with os.fdopen(fd, 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines) + '\n')
os.chmod(tmp, 0o600)
os.replace(tmp, '.env')
subprocess.run(['osascript', '-e', 'display alert "저장했어요. 채팅에 \\"넣었어\\"라고 말해 주세요."'], capture_output=True)
print('저장했어요.')
PY
