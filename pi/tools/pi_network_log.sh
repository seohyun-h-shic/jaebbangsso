#!/bin/bash
# 파이에서 관리자 권한으로 한 번 실행한다:  sudo bash pi_network_log.sh
# 되돌리기:                                  sudo bash pi_network_log.sh --remove
#
# 학교 Wi-Fi에서 주소(DHCP)를 받지 못하는 원인을 찾으려고, 시스템 기록을 전원을 꺼도 남게 한다.
#   1. 기록을 메모리가 아니라 SD 카드에 남긴다. 최대 200MB, 30초마다 저장(전원을 뽑아도 거의 남는다).
#   2. NetworkManager 의 DHCP 과정만 자세히 기록한다. Wi-Fi 비밀번호는 기록하지 않는다.
# 파일 두 개를 새로 만들 뿐 기존 설정 파일은 고치지 않는다. 다시 시작해야 적용된다.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
JOURNAL=/etc/systemd/journald.conf.d/90-jaebbangso.conf
NETWORK=/etc/NetworkManager/conf.d/90-jaebbangso-log.conf

[ "$(id -u)" = 0 ] || { echo "관리자 권한이 필요합니다: sudo bash $0"; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  rm -f "$JOURNAL" "$NETWORK"
  echo "설정을 지웠습니다. 파이를 다시 시작하면 원래대로 돌아갑니다. 쌓인 기록은 /var/log/journal 에 남아 있습니다."
  exit 0
fi

mkdir -p "$(dirname "$JOURNAL")" "$(dirname "$NETWORK")" /var/log/journal
printf '[Journal]\nStorage=persistent\nSystemMaxUse=200M\nSyncIntervalSec=30s\n' > "$JOURNAL"
printf '[logging]\nlevel=INFO\ndomains=DEFAULT,DHCP4:TRACE\n' > "$NETWORK"
chmod 644 "$JOURNAL" "$NETWORK"

# 적용될 값을 다시 읽어 확인한다. 틀리면 되돌린다.
if ! systemd-analyze cat-config systemd/journald.conf | grep -E '^Storage=' | tail -1 | grep -qx 'Storage=persistent' \
   || ! NetworkManager --print-config 2>&1 | grep -q 'DHCP4:TRACE'; then
  rm -f "$JOURNAL" "$NETWORK"
  echo "설정 확인에 실패해 되돌렸습니다. 바뀐 것은 없습니다."
  exit 1
fi
echo "기록 설정을 마쳤습니다."

if [ "${1:-}" = "--reboot" ]; then
  echo "10초 뒤 파이를 다시 시작합니다. (그만두려면 Ctrl+C)"
  sleep 10
  systemctl reboot
else
  echo "파이를 다시 시작하면 적용됩니다."
fi
