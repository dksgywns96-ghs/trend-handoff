#!/bin/bash
# GHS_mac(메인 맥)에서 실행 · H_mac 이 SSH 로 들어올 수 있게 공개 키 한 줄을 허용해요.
# 쓰는 법:  bash gm_authorize_h_mac.sh "ssh-ed25519 AAAA... H_mac"
# (공개 키는 H_mac 의 h_mac_setup.sh 가 마지막에 화면에 보여 줘요. 비밀 키 아님 · 공개해도 돼요.)
set -e
KEY="$1"
if [ -z "$KEY" ] || [[ "$KEY" != ssh-* ]]; then echo "공개 키 한 줄(ssh-ed25519 로 시작)을 따옴표로 감싸서 넣어 주세요"; exit 1; fi
mkdir -p ~/.ssh && chmod 700 ~/.ssh
touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
if grep -qF "$KEY" ~/.ssh/authorized_keys; then echo "이미 허용돼 있어요"; else echo "$KEY" >> ~/.ssh/authorized_keys; echo "허용했어요(H_mac)"; fi
# 원격 로그인(SSH) 켜져 있는지 확인(포트 22)
if nc -z 127.0.0.1 22 2>/dev/null; then echo "✅ 원격 로그인 켜져 있음"; else
  echo "⚠️ 원격 로그인이 꺼져 있어요 → 시스템 설정 > 일반 > 공유 > '원격 로그인' 켜기(관리자 비밀번호는 직접 입력) 후 허용 사용자에 이 계정이 있는지 확인"; fi
echo "되돌리기: ~/.ssh/authorized_keys 에서 그 H_mac 줄을 지우면 돼요"
