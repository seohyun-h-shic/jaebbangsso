# 재빵소 부스용 파일

학교 빵 자판기 앞 카메라 화면을 학생 사이트 `https://jaebbangsso.vercel.app/`로 보여 준다. 방문자는 QR을 찍어 그 사이트로 들어온다.
파이는 보는 사람이 있을 때만 1초에 사진 1장을 사이트로 올리고, 사진은 어디에도 남기지 않는다. 파이가 직접 내보내던 교내용 시청 화면(8080 포트)과 이어지는 영상(MJPEG·H.264)은 2026-12-16에 없앴다.
지금 기준은 [`docs/HANDOFF.md`](../docs/HANDOFF.md) 0번, 검증 기록은 [`VERIFICATION.md`](VERIFICATION.md)다. 이 문서는 2026-12-16에 새 구조에 맞춰 고쳤다.

## 들어 있는 것

| 파일 | 어디서 쓰나 | 하는 일 |
|---|---|---|
| `jaebbangso.py` | 라즈베리 파이 | 카메라를 읽어 학생 사이트로 사진을 올린다. 관리자용 송출 콘솔도 들어 있다. 이 파일 하나만 옮기면 된다 |
| `jaebbangso.service` | 라즈베리 파이 | 파이가 켜질 때 자동으로 실행하게 하는 등록 파일 |
| `setup_pi.py` | 라즈베리 파이 | 최초 1회 실행. OpenCV를 설치하고 위 등록 파일을 이 파이에 맞게 고쳐 등록한다 |
| `console.command` · `console.cmd` | 담당자 노트북 (맥 · Windows) | 더블클릭하면 파이에 SSH로 연결해 송출 콘솔을 브라우저에 띄운다 |
| `qr.html` | 담당자 노트북·태블릿 | 학생 사이트 주소의 QR 안내 화면을 만든다(주소가 미리 들어 있다). 송출 콘솔을 열 수 없을 때의 예비다. 인터넷이 없어도 된다 |
| `tests/` | 만드는 PC | 단위 테스트 |
| `tools/embed_font.py` | 만드는 PC | 화면 문구에 쓰인 글자만 Jua 글꼴에서 추려 `jaebbangso.py`(송출 콘솔)와 `qr.html`에 넣는다 |
| `tools/embed_qr.py` | 만드는 PC | `qr.html`을 `jaebbangso.py` 안에 넣는다(송출 콘솔의 QR 화면) |
| `font-src/Jua-Regular.ttf` | 만드는 PC | 글꼴 원본. 파이로 옮기지 않는다 |

사이트는 두 개다.

| 사이트 | 주소 | 쓰는 사람 |
|---|---|---|
| 학생용 시청 화면 | `https://jaebbangsso.vercel.app/` | 방문자. 파이가 아니라 인터넷의 사이트다 |
| 사이트 관리 화면 | `https://jaebbangsso.vercel.app/admin` | 담당자. 운영 시간·카메라 공개 전원·시청 제한·송출 설정을 정한다 |
| 관리자용 송출 콘솔 | `http://127.0.0.1:8081/` | 담당자. 파이 안에서만 열리고, 노트북에서는 SSH 연결로 연다 |

파이가 여는 포트는 송출 콘솔(8081, 파이 안에서만) 하나다. 사이트 저장소는 `jaebbangso-vercel/`(GitHub `jokerboy0974/jaebbangsso`)이고 사용법은 `MANUAL-INTERNET.md`에 있다.

## 0. 처음 한 번: 파일 옮기기와 설치

파이로 옮길 파일은 `jaebbangso.py`, `jaebbangso.service`, `setup_pi.py` 세 개다. 노트북에는 `console.command`(맥) 또는 `console.cmd`(Windows)와 `qr.html`을 둔다.

1. 파이를 Wi-Fi에 연결하고 SSH를 켠다(`sudo raspi-config` → Interface Options → SSH).
2. 노트북에서 세 파일을 파이로 보낸다(`booth` 폴더에서 실행. `pi`와 주소는 자기 파이에 맞춘다).

   ```bash
   ssh pi@raspberrypi.local "mkdir -p jaebbangso"
   scp jaebbangso.py jaebbangso.service setup_pi.py pi@raspberrypi.local:jaebbangso/
   ```

3. 파이에서(SSH 또는 Raspberry Pi Connect) 설치와 등록을 한다. `sudo`를 붙이지 않는다.

   ```bash
   cd ~/jaebbangso
   python3 setup_pi.py
   ```

   OpenCV가 없으면 설치하고(인터넷 필요), 자동 실행을 등록해 바로 켠 뒤 접속 주소와 노트북에 적을 주소를 알려 준다.
   점검만 하려면 `python3 setup_pi.py --check`, 자동 실행을 없애려면 `python3 setup_pi.py --remove`.
   **sudo 비밀번호를 모르면**(자동 로그인으로만 쓰던 파이) `python3 setup_pi.py --user`로 등록한다. sudo 없이 그 사용자의 자동 실행으로 등록하며, 전원을 켜면 함께 켜지는 것과 콘솔의 `다시 시작`은 같다. OpenCV가 없으면 이 방식으로는 설치하지 못한다(설치에는 sudo가 필요하다).
   폴더 경로에 빈칸이나 한글이 있으면 등록하지 않는다(`/home/pi/jaebbangso`처럼 영문 폴더를 쓴다).

4. 노트북의 SSH 키를 파이에 등록한다(2번의 "최초 1회 준비").

## 1. 파이에서 직접 실행 (자동 실행을 쓰지 않을 때)

```bash
sudo apt install -y python3-opencv python3-numpy   # 최초 1회 (setup_pi.py 를 실행했으면 건너뛴다)
python3 jaebbangso.py                              # 실제 카메라 (USB 웹캠)
python3 jaebbangso.py --sample                     # 카메라 없이 테스트 영상으로 화면만 시험
```

자동 실행이 켜져 있으면 같은 포트를 이미 쓰고 있어 직접 실행은 "포트를 열 수 없습니다"로 끝난다. 먼저 `sudo systemctl stop jaebbangso`로 끈다.

시작하면 학생 사이트와 파이의 주소가 나온다. 파이의 주소가 바뀌면 다시 알려 준다(10초마다 확인).

```
══════════════════════════════════════════════
  재빵소 실행 중
  학생 사이트 https://jaebbangsso.vercel.app
  파이 주소   10.20.30.40 (wlan0)  (노트북의 console 접속용)
  Wi-Fi       SCHOOL-WIFI
  송출 콘솔   http://127.0.0.1:8081/  (이 파이에서만)
══════════════════════════════════════════════
```

- **학생 사이트** : QR에 넣는 주소다. 파이의 주소와 상관없이 늘 같다.
- **파이 주소** : 노트북에서 송출 콘솔을 열 때(SSH)만 쓴다. 방문자에게 알려 줄 주소가 아니다.
- **송출 콘솔** `http://127.0.0.1:8081/` : 파이 안에서만 열린다. 노트북에서 여는 방법은 2번에 있다.
- 끝낼 때는 송출 콘솔의 `프로그램 종료` 또는 터미널의 `Ctrl+C`.
- 카메라를 열지 못하거나 선이 빠지면 종료하지 않고 3초마다 다시 시도한다.
- 사이트가 닫혀 있는 동안(운영 시간 밖, 수업 시간, 카메라 공개 전원 끔)에는 카메라 장치를 열지 않는다. 카메라 표시등도 꺼진다.

### 옵션

| 옵션 | 기본값 | 뜻 |
|---|---|---|
| `--sample` | 끔 | 카메라 대신 테스트 영상 |
| `--admin-port` | 8081 | 송출 콘솔 포트. 파이 안에서만 열린다 |
| `--camera-index` | 0 | USB 카메라 번호 |
| `--crop x,y,w,h` | 없음 | 자판기만 보이게 잘라서 올린다 (카메라 화면 기준 좌표. Brio 300은 1920×1080) |
| `--denoise` | 끔 | 약한 노이즈 제거. 파이의 부담이 늘어난다 |
| `--height` / `--quality` | 720 / 70 | 올리는 사진의 높이·JPEG 품질 |
| `--set-upload` | — | 학생 사이트 주소와 장치 토큰을 등록하고 끝낸다 |

- 영역·높이·품질은 송출 콘솔과 사이트 관리 화면에서도 바꿀 수 있다. 사이트 관리 화면에서 저장한 값이 있으면 파이가 받아 와 그 값을 쓴다. 파이에서 쓰는 값은 `jaebbangso.py` 옆의 `jaebbangso.json`에 저장된다.
- 시청 제한(1회 시간, 하루 시간, 다시 보기까지 기다리는 시간)과 하루 송출 시간은 파이가 아니라 사이트 관리 화면에서 정한다.
- 옛 옵션(`--port`, `--watch-seconds`, `--cooldown`, `--daily-seconds`, `--max-viewers`, `--session-mib`, `--max-fps`)은 받기만 하고 무시한다. 등록해 둔 자동 실행이 옛 옵션을 달고 있어도 멈추지 않게 하기 위해서다.
- 사진 한 장의 크기는 장면·높이·품질에 따라 달라진다. 2026-12-16 맥 안 시험(합성 화면, 720p)에서는 약 36 KB였다. 실제 카메라 값은 아직 재지 않았다.

### 자동 실행 (최초 1회 등록)

`python3 setup_pi.py`가 이 등록을 대신 해 준다(0번). 손으로 하려면 `jaebbangso.service` 안의 `User`와 경로 두 곳을 자기 파이에 맞게 고친 뒤 등록한다.

```bash
sudo cp jaebbangso.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now jaebbangso
journalctl -u jaebbangso -f          # 접속 주소 안내를 본다
```

등록하면 파이가 켜질 때 함께 켜지고, 비정상 종료하면 다시 켜진다. 콘솔의 `다시 시작`은 이 방식으로 켜졌을 때만 보인다. 콘솔의 `프로그램 종료`로 끄면 파이를 다시 켜거나 `sudo systemctl start jaebbangso`를 할 때까지 꺼져 있다.

`python3 setup_pi.py --user`로 등록했으면 명령에 `sudo`를 빼고 `--user`를 붙인다.

```bash
systemctl --user status jaebbangso     # 상태
systemctl --user start jaebbangso      # 콘솔의 "프로그램 종료" 뒤 다시 켜기 (stop 은 끄기)
journalctl --user-unit jaebbangso -f   # 출력 보기
```

### 사진을 올리는 방식

- 파이는 몇 초마다 사이트에 "보는 사람이 있는지" 묻는다. 있으면 1초에 사진 1장을 올리고, 없으면 30초마다 살아 있다는 신호만 보낸다. 재생을 누른 뒤 첫 사진까지 최대 약 5초 걸린다.
- 사이트는 가장 새 사진 1장만 갖고 있다. 다음 사진이 덮어쓰고, 더 오지 않으면 3초 뒤 지워진다.
- 파이는 사진을 메모리에서만 만든다. 파일로 남기는 것(녹화, 사진, 접속 기록)은 없다.
- 시청 제한은 사이트가 맡는다. 일시 정지하거나 다른 탭으로 가면 시청 시간이 멈춘다. 값은 사이트 관리 화면에서 정한다.
- 하루 송출 시간(기본 45분, 관리 화면에서 5~90분)을 다 쓰면 그날은 새로 볼 수 없다. 무료 요금제 한도를 넘지 않게 하려는 장치다.

## 2. 송출 콘솔 (담당자 노트북에서)

### 최초 1회 준비

1. 파이에서 SSH를 켠다: `sudo raspi-config` → Interface Options → SSH. (Raspberry Pi Imager에서 미리 켰으면 건너뛴다)
2. 노트북에서 키를 만들고 파이에 등록한다. 이후에는 비밀번호를 묻지 않는다.
   - 맥: `ssh-keygen -t ed25519` 뒤에 `ssh-copy-id 사용자@파이주소`
   - Windows(PowerShell): `ssh-keygen -t ed25519` 뒤에 `type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh 사용자@파이주소 "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"`
3. 맥은 실행 권한을 준다: `chmod +x console.command`. 처음 열 때 차단 안내가 뜨면 우클릭 → 열기로 한 번 허용한다.

개인 키(`~/.ssh/id_ed25519`)는 노트북에만 둔다. 다른 사람에게 주거나 저장소에 올리지 않는다.

### 열기

1. `console.command`(맥) 또는 `console.cmd`(Windows)를 더블클릭한다.
2. 처음에는 `사용자@파이주소`를 묻는다(예: `pi@raspberrypi.local`, `pi@10.20.30.40`). 연결되면 같은 폴더의 `console-host.txt`에 적어 두고 다음부터 묻지 않는다.
3. 브라우저에 송출 콘솔(`http://127.0.0.1:8081/`)이 뜬다. 검은 창을 닫으면 연결이 끊긴다.

처음 연결할 때 ssh가 "호스트를 믿겠느냐(fingerprint)"고 묻는다. 파이가 켜져 있고 노트북과 같은 Wi-Fi일 때만 `yes`라고 답한다. 파이가 없는 네트워크에서는 `raspberrypi.local` 같은 이름이 통신사 안내 서버(바깥 주소)로 풀릴 수 있어, 그때 `yes`를 누르거나 비밀번호를 적으면 안 된다. 헷갈리면 이름 대신 파이의 IP 주소(`pi@10.20.30.40` 형태)를 적는다.

파이의 주소가 바뀌어 연결이 안 되면 `n`을 눌러 새 주소를 적는다. 주소를 모르면 Raspberry Pi Connect로 파이에 들어가 `python3 setup_pi.py --check`나 `hostname -I`로 확인한다.

### 콘솔에서 하는 일

| 영역 | 내용 |
|---|---|
| 미리보기 | 카메라가 찍는 전체 화면(1초마다 갱신). 초록 테두리 안쪽만 사이트로 올라간다. 사이트가 닫혀 카메라 장치를 꺼 둔 동안에는 나오지 않는다 |
| 방송 시작·중지 | 중지하면 사진을 올리지 않아 방문자에게 "카메라 꺼짐"으로 보인다. 프로그램은 켜진 채로 있다 |
| QR 안내 화면 열기 | 학생 사이트 주소의 QR 안내 화면이 새 탭에 열린다. 전체 화면·인쇄 버튼이 있다. 사이트 주소는 바뀌지 않으므로 한 번 인쇄하면 된다 |
| 내보낼 영역 | 미리보기 위를 끌거나 숫자를 적고 `영역 적용`. `전체 화면으로`를 누르면 자르지 않는다 |
| 상태 | 학생 사이트, 인터넷 송출(대기·올리는 중·한도 등), 카메라, 파이 주소 |
| 사진 | 높이와 품질을 고치고 `사진 설정 저장` |
| 프로그램 | 종료, 다시 시작(자동 실행으로 켜졌을 때만) |

콘솔에는 카메라 주소를 넣는 칸이 없다. 포트, 카메라 번호, `--sample`은 콘솔에서 바꿀 수 없다. 시청 제한은 콘솔이 아니라 사이트 관리 화면에 있다.

### 인터넷 송출 등록 (최초 1회)

같은 폴더에 `jaebbangso-upload.env`가 있어야 학생 사이트(`https://jaebbangsso.vercel.app`)로 사진을 올린다. 파일이 없으면 아무것도 내보내지 않고, 학생 사이트에는 "연결 대기 중"으로 보인다.

```bash
python3 jaebbangso.py --set-upload
```

사이트 주소와 장치 토큰을 묻고, 사이트가 토큰을 받아들일 때만 저장한다(본인만 읽는 파일). 저장한 뒤 프로그램을 다시 시작한다. 콘솔의 "상태"에 "학생 사이트"와 "인터넷 송출" 줄이 생긴다. 토큰은 콘솔 화면으로 나가지 않는다. 순서와 표시 읽는 법은 `MANUAL-INTERNET.md`.

## 3. QR 안내 화면 (예비: 콘솔을 열 수 없을 때)

1. 노트북에서 `qr.html`을 더블클릭한다.
2. 접속 주소 칸에 학생 사이트 주소(`https://jaebbangsso.vercel.app`)가 들어 있다. 그대로 둔다. 파이의 주소를 넣으면 안 된다(파이에는 방문자 화면이 없다).
3. (선택) Wi-Fi 이름을 적으면 ①번 순서에 함께 나온다.
4. `QR 만들기`를 누른다. 오른쪽 위 버튼으로 주소 바꾸기 · 크게 보기(전체 화면) · 인쇄(A4 한 장)를 할 수 있다.

`qr.html#jaebbangsso.vercel.app`처럼 주소를 붙여 열면 바로 안내 화면이 뜬다. 입력한 값은 저장하지 않는다.

## 4. 현장에서 쓰는 순서

1. 삼각대에 파이와 카메라를 놓고 전원을 켠다. 자동 실행을 등록했으면 프로그램이 함께 켜진다.
2. 노트북에서 `console.command`(맥) 또는 `console.cmd`(Windows)를 더블클릭한다.
3. 송출 콘솔의 미리보기로 화면을 확인하고 필요하면 내보낼 영역을 맞춘다.
4. 사이트 관리 화면(`/admin`)에서 운영 시간과 "카메라 공개 전원"을 확인한다.
5. `QR 안내 화면 열기`를 눌러 전체 화면으로 띄우거나 인쇄해 붙인다. 사이트 주소는 바뀌지 않으므로 인쇄본은 한 번만 만들면 된다.
6. **자기 휴대폰으로 QR을 찍어 사진이 나오는지 먼저 확인한다.** 휴대폰은 학교 Wi-Fi든 모바일 데이터든 상관없다("학교 안에서만 보기"를 켠 날은 학교 Wi-Fi이거나 위치 확인을 거쳐야 한다).
7. 끝나면 사이트 관리 화면에서 "카메라 공개 전원"을 끄거나, 콘솔에서 `방송 중지` 또는 `프로그램 종료`를 누른다.

콘솔을 열 수 없을 때는 `qr.html`을 열어 그대로 QR을 만든다(3번). 파이를 손봐야 하면 Raspberry Pi Connect로 들어간다.

학생 사이트에 사진이 나오지 않을 때

- 사이트에 "연결 대기 중"이 뜨면 파이가 인터넷에 붙지 못한 것이다. 파이의 Wi-Fi부터 본다. 이 학교에서는 아침에 파이가 주소를 받지 못한 일이 두 번 있었다(2026-12-15, 12-16. `VERIFICATION.md` 6.15·6.29).
- "카메라 꺼짐"이면 관리 화면의 "카메라 공개 전원"과 운영 시간·시간표를 본다.
- "오늘 보여 줄 시간을 다 썼어요"이면 하루 송출 시간을 다 쓴 것이다. 관리 화면 "송출 설정"에서 늘릴 수 있다(무료 한도 안내가 함께 나온다).
- 노트북에서 송출 콘솔이 안 열릴 때: **이 학교의 Wi-Fi는 같은 이름을 무선 장비 여러 대가 내고, 장비에 따라 네트워크가 다르다**(2026-12-14 확인. `172.16.x.x`와 `11.106.x.x`). 파이와 같은 무선 장비에 붙은 노트북만 파이에 닿는다. 노트북의 Wi-Fi를 껐다 켜거나 파이 가까이로 간다. 안 되면 Raspberry Pi Connect를 쓴다.
- 학교 Wi-Fi가 SSH(22번 포트)를 막아도 콘솔이 안 열린다. 이때도 Raspberry Pi Connect를 쓴다.

## 5. 화면 문구나 `qr.html`을 고쳤을 때 (만드는 PC에서)

Jua 글꼴은 화면에 쓰는 글자만 추려 넣었다. 문구에 새 글자가 생기면 그 글자만 기본 고딕으로 보이므로 글꼴을 다시 넣는다. `qr.html`을 고쳤으면 이어서 `jaebbangso.py` 안의 사본도 다시 넣는다.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install fonttools brotli
.venv\Scripts\python -I -X utf8 booth\tools\embed_font.py
.venv\Scripts\python -X utf8 booth\tools\embed_qr.py
```

`jaebbangso.py`와 `qr.html` 안의 `<jua-font>` 표시 사이, `jaebbangso.py`의 `<qr-page>` 표시 사이가 새로 쓰인다. 그 부분은 손으로 고치지 않는다. 사본이 `qr.html`과 다르면 테스트가 실패한다.
송출 콘솔은 `jaebbangso.py` 안의 `CONSOLE_HTML`·`CONSOLE_JS`에 있다. 학생용 화면은 여기에 없고 사이트 저장소(`jaebbangso-vercel/web-dashboard/`)에 있다.
`embed_font.py`는 2026-12-16에 송출 콘솔 문구를 읽도록 고쳤지만, 이 맥에는 `fonttools`가 없어 고친 뒤로 실행해 보지 않았다. 지금 `jaebbangso.py` 안의 글꼴은 옛 방문자 화면 문구로 추린 것이 그대로 들어 있다.

## 6. 테스트 (만드는 PC에서)

```powershell
.venv\Scripts\python -m pip install opencv-python numpy   # QR 판독 테스트에만 필요
.venv\Scripts\python -X utf8 -m unittest discover -s booth\tests -v
```

- `test_jaebbangso.py` : 사이트로 사진 올리기(가짜 사이트·가짜 시계), 송출 콘솔(가짜 카메라), 설정 저장 파일. OpenCV 없이 돈다.
- `local_site.mjs` : 사이트 코드를 이 PC 안에서만 띄우는 시험 서버(가짜 저장소, 시험용 관리자). 실제 사이트와 값을 주고받지 않는다.
- `test_deploy_files.py` : 파이·노트북으로 옮기는 파일의 형식(서비스 파일, `setup_pi.py`, 줄바꿈, 두 실행 파일의 SSH 옵션).
- `test_qr.py` : 헤드리스 크롬·엣지로 `qr.html`을 실제로 열어 만든 QR을 OpenCV로 판독한다. 크롬·엣지나 OpenCV가 없으면 건너뛴다.

## 지키는 것

- 학생 화면에는 카메라 주소를 입력하거나 바꾸는 칸이 없다. 사진 주소는 같은 사이트의 정해진 경로뿐이고, 시청을 시작한 화면이 받은 열쇠가 있어야 열린다.
- 비밀번호·키가 코드와 저장소에 없다. 장치 토큰은 파이의 `jaebbangso-upload.env`(본인만 읽는 파일)와 Vercel 환경 변수에만 있다. 관리자 비밀번호는 Vercel 환경 변수에 해시로만 있다.
- 파이는 바깥에서 들어오는 연결을 받지 않는다. 사이트로 나가는 HTTPS 요청만 한다. 송출 콘솔은 `127.0.0.1`에서만 열리고, 노트북의 접속 권한은 SSH 키가 맡는다.
- 송출 콘솔에도 카메라 주소를 넣는 칸이 없다. `jaebbangso.json`에는 숫자 설정만 들어간다.
- 사진은 파이에도 사이트에도 남기지 않는다(사이트는 가장 새 1장을 3초까지만 갖고 있다).

## 글꼴

Jua — Copyright 2018 The BM JUA Project Authors, [SIL Open Font License 1.1](https://openfontlicense.org). 원본은 `github.com/google/fonts`의 `ofl/jua`에서 받았다.
글꼴에 없는 기호(`·`, `‘ ’`, `×`)는 기기의 기본 고딕으로 나온다.
