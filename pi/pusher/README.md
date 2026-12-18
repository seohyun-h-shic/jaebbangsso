# 파이를 Vercel 판 송출기로 바꾸기

> **지금 쓰는 방식이 아니다(2026-12-15).** 기본은 `jaebbangso.py`에 들어 있는 인터넷 송출이고, 설명서는 `../MANUAL-INTERNET.md`다.
> 이 폴더는 저장소의 `pusher.py`를 쓰는 대안이다. 빵 칸 수 판별이 필요할 때만 쓴다. 이 방식에서는 송출 콘솔을 쓸 수 없다.

대상: 이 프로젝트의 파이(`shic@shicberry`, sudo 없음). 사이트는 `https://jaebbangso.vercel.app`, 코드는 GitHub `pierrvel/jaebbangso`.
파이는 인터넷에만 연결돼 있으면 된다. 노트북과 같은 Wi-Fi일 필요가 없다(Pi Connect 원격 셸로 작업).

| 파일 | 역할 |
|---|---|
| `setup_pusher.sh` | 주소·장치 토큰을 받아 저장하고, 토큰을 확인하고, 자동 실행을 등록한다. 시작하지는 않는다 |
| `check_view.py` | 올라갈 화면 한 장을 파이 안에 저장해 보여 준다. 아무것도 올리지 않는다 |
| `jaebbangso-pusher.service` | sudo 없이 쓰는 자동 실행 등록 파일 |

## 순서

1. 파이에 코드 받기

   ```bash
   git clone https://github.com/pierrvel/jaebbangso ~/jaebbangso-vercel
   ```

2. 이 폴더의 세 파일을 파이의 `~/jaebbangso-pusher/`에 넣는다.

3. 등록. 장치 토큰은 담당자가 직접 입력한다(화면에 보이지 않는다).

   ```bash
   bash ~/jaebbangso-pusher/setup_pusher.sh
   ```

4. 화각 확인. 학교 Wi-Fi 판을 멈추고 한 장을 저장한다.

   ```bash
   systemctl --user stop jaebbangso; python3 ~/jaebbangso-pusher/check_view.py
   ```

   `~/jaebbangso-view/full.jpg`(원본)와 `view.jpg`(올라갈 화면)를 Pi Connect 화면 공유로 연다.
   `~/jaebbangso-vercel/edge-pi/camera.env`에 `BREAD_CROP` 또는 `BREAD_QUAD`를 적고 다시 실행한다.
   **`view.jpg`에 유리창 밖(지나가는 사람)이 보이지 않을 때까지 반복한다.**

5. 송출 시작

   ```bash
   systemctl --user enable --now jaebbangso-pusher
   ```

   ```bash
   systemctl --user disable jaebbangso
   ```

6. 확인: `journalctl --user-unit jaebbangso-pusher -n 20`, 그리고 사이트에서 화면이 나오는지 본다.

되돌리기: `systemctl --user disable --now jaebbangso-pusher; systemctl --user enable --now jaebbangso`

## 알아 둘 것

- `BREAD_QUAD`는 작은따옴표로 감싼다: `BREAD_QUAD='0.22,0.08;0.74,0.09;0.76,0.78;0.20,0.77'`. 저장소 예시처럼 따옴표 없이 적으면 송출기가 시작되지 않는다(맥에서 재현).
- 화각을 정하지 않으면 화면 전체가 인터넷에 올라간다. `check_view.py`가 이 상태를 경고한다.
- 송출 시간은 파이 코드에 평일 07:55~17:05로 고정돼 있다. 관리자 화면의 시간·카메라 끄기는 파이에 전달되지 않는다. 그 밖의 시간에 시험하려면 서비스를 멈추고 `bash ~/jaebbangso-vercel/scripts/run-pusher.sh --always-on`으로 직접 실행하고, 관리자 화면에서도 상시 운영으로 바꿔야 한다.
- 저장소의 `scripts/preview-camera.sh`는 쓰지 않는다. 자르지 않은 화면을 Wi-Fi(8081)에 열고, 필요하면 `sudo apt-get`을 실행한다.
- 카메라는 한 프로그램만 쓴다. 송출기를 켜면 학교 Wi-Fi 판(`jaebbangso`, 8080)이 멈춘다.
