#!/usr/bin/env bash
# 이 파이(sudo 없음)에 재빵소 Vercel 판 송출기를 등록한다. 등록만 하고 시작하지는 않는다.
# 사용: bash setup_pusher.sh [저장소 폴더]     (기본: ~/jaebbangso-vercel)
set -euo pipefail

repo="${1:-$HOME/jaebbangso-vercel}"
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
env_file="$repo/edge-pi/camera.env"
unit_dir="$HOME/.config/systemd/user"
unit="$unit_dir/jaebbangso-pusher.service"

if [[ ! -f "$repo/edge-pi/pusher.py" ]]; then
  echo "저장소가 없습니다: $repo" >&2
  echo "먼저: git clone https://github.com/pierrvel/jaebbangso \"$repo\"" >&2
  exit 1
fi
if [[ "$repo" == *" "* ]]; then
  echo "폴더 경로에 빈칸이 있으면 등록할 수 없습니다: $repo" >&2
  exit 1
fi
if ! python3 -c 'import cv2, numpy' 2>/dev/null; then
  echo "python3 에 OpenCV·NumPy 가 없습니다." >&2
  exit 1
fi

# 1) 주소와 장치 토큰. 토큰은 화면에 보이지 않고, 이 파일에만 저장된다(본인만 읽기).
if [[ -f "$env_file" ]]; then
  echo "설정 파일이 이미 있어 그대로 둡니다: $env_file"
else
  read -rp "사이트 주소 [https://jaebbangso.vercel.app]: " site
  site="${site:-https://jaebbangso.vercel.app}"
  read -rsp "장치 토큰(입력해도 화면에 보이지 않습니다): " token
  echo
  if [[ -z "$token" ]]; then
    echo "토큰이 비어 있습니다." >&2
    exit 1
  fi
  (
    umask 077
    {
      printf 'BREAD_UPLOAD_URL=%q\n' "${site%/}/api/device/frame"
      printf 'BREAD_DEVICE_TOKEN=%q\n' "$token"
      echo '# 화각: 둘 중 하나를 정한 뒤 송출을 시작한다(정하지 않으면 화면 전체가 올라간다)'
      echo '# BREAD_QUAD 는 반드시 작은따옴표로 감싼다(세미콜론 때문에 따옴표가 없으면 송출기가 시작되지 않는다)'
      echo '# BREAD_CROP=0.12,0.06,0.76,0.88'
      echo "# BREAD_QUAD='0.22,0.08;0.74,0.09;0.76,0.78;0.20,0.77'"
    } > "$env_file"
  )
  unset token
fi
chmod 600 "$env_file"

# 2) 토큰 확인: 사진 없이 생존 신고만 보낸다(토큰은 명령줄에 드러나지 않게 표준 입력으로 넘긴다).
set -a
# shellcheck disable=SC1090
source "$env_file"
set +a
code="$(printf 'Authorization: Bearer %s\n' "$BREAD_DEVICE_TOKEN" | curl -s -m 15 -o /dev/null -w '%{http_code}' \
  -X POST -H @- -H 'Content-Type: application/json' -d '{}' "${BREAD_UPLOAD_URL}?heartbeat=1" || true)"
case "$code" in
  200) echo "토큰 확인: 서버가 받아들였습니다." ;;
  403) echo "토큰 확인: 서버가 거절했습니다(403). $env_file 을 지우고 다시 실행하십시오." >&2; exit 1 ;;
  *)   echo "토큰 확인: 서버에 닿지 못했습니다(응답 $code). 인터넷을 확인하십시오." >&2; exit 1 ;;
esac

# 3) 사용자 단위 등록(시작하지 않는다)
mkdir -p "$unit_dir"
sed "s|@REPO@|$repo|g" "$here/jaebbangso-pusher.service" > "$unit"
systemctl --user daemon-reload
echo "등록: $unit"
if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  echo "주의: 로그인 없이도 부팅 때 켜지게 하려면 'loginctl enable-linger' 가 필요합니다."
fi

cat <<EOF

아직 송출을 시작하지 않았습니다. 순서:
  1. 화각 확인   systemctl --user stop jaebbangso; python3 "$here/check_view.py" "$repo"
  2. $env_file 에 BREAD_CROP 또는 BREAD_QUAD 를 적고 1번을 다시 실행
  3. 송출 시작   systemctl --user enable --now jaebbangso-pusher
                 systemctl --user disable jaebbangso
  되돌리기       systemctl --user disable --now jaebbangso-pusher; systemctl --user enable --now jaebbangso
EOF
