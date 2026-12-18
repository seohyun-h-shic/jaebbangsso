#!/bin/bash
# 재빵소 송출 콘솔 열기 (맥용). 더블클릭하면 파이에 SSH로 연결해 콘솔을 브라우저에 띄운다.
# 이 창을 닫거나 Ctrl+C 를 누르면 연결이 끊긴다. 처음 한 번은 실행 권한이 필요하다: chmod +x console.command
cd "$(dirname "$0")" || exit 1

PORT=8081                    # 이 노트북에서 여는 포트
REMOTE=8081                  # 파이의 송출 콘솔 포트 (--admin-port)
SAVED=console-host.txt       # 지난번에 연결된 주소. 저장소에 넣지 않는다
URL="http://127.0.0.1:$PORT/"

waiter=""
cleanup() {
  if [ -n "$waiter" ]; then
    kill "$waiter" 2>/dev/null
  fi
}
trap cleanup EXIT
trap 'echo; echo "연결을 끊었습니다."; exit 0' INT
trap 'exit 0' HUP TERM

target=""
if [ -f "$SAVED" ]; then
  target="$(head -n 1 "$SAVED" | tr -d '[:space:]')"
fi

while true; do
  if [ -z "$target" ]; then
    echo
    echo "파이의 사용자 이름과 주소를 적어 주세요."
    echo "  예: pi@raspberrypi.local  또는  pi@10.20.30.40"
    printf "> "
    read -r target || exit 1
    target="$(printf '%s' "$target" | tr -d '[:space:]')"
    if [ -z "$target" ]; then
      exit 1
    fi
  fi
  # 글자를 하나씩 적는다. A-Z 같은 범위는 터미널 언어 설정(en_US.UTF-8 등)에 따라 é·ô 같은 글자까지 통과시킨다.
  case "$target" in
    -*|*[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@._:-]*)
      echo "주소에 쓸 수 없는 글자가 있습니다. 사용자@주소 형태로 적어 주세요."
      target=""
      continue
      ;;
  esac

  echo "$target 에 연결합니다. 이 창을 닫으면 연결이 끊깁니다."
  echo "연결되면 브라우저가 열립니다. 열리지 않으면 직접 여세요: $URL"
  # 콘솔이 열릴 때까지 기다렸다가 브라우저를 띄우고, 된 주소를 적어 둔다.
  (
    tries=0
    while [ "$tries" -lt 180 ]; do
      if curl -fs -o /dev/null --max-time 2 "${URL}status.json"; then
        printf '%s\n' "$target" > "$SAVED"
        open "$URL" 2>/dev/null || xdg-open "$URL" 2>/dev/null
        exit 0
      fi
      tries=$((tries + 1))
      sleep 1
    done
  ) &
  waiter=$!

  ssh -N -o ExitOnForwardFailure=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
      -L "127.0.0.1:$PORT:127.0.0.1:$REMOTE" -- "$target"
  code=$?
  cleanup
  waiter=""

  echo
  if [ "$code" -eq 0 ]; then
    echo "연결을 끊었습니다."
    exit 0
  fi
  echo "연결하지 못했거나 연결이 끊겼습니다. (ssh 종료 코드 $code)"
  echo "  - 노트북과 파이가 같은 Wi-Fi인지, 파이가 켜져 있는지 확인하세요."
  echo "  - 파이의 주소가 바뀌었으면 새 주소를 적어 주세요."
  echo "  - 이 노트북의 $PORT 번 포트를 다른 창이 쓰고 있으면 그 창을 닫으세요."
  printf "다시 연결하려면 y, 다른 주소를 적으려면 n, 끝내려면 Enter 를 누르세요: "
  read -r answer || exit 1
  case "$answer" in
    y|Y) ;;
    n|N) target="" ;;
    *) exit 1 ;;
  esac
done
