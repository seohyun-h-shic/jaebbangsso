# 재빵소 인수인계서 (2026 → 2027)

서현고등학교(Seohyun High School) 동아리 SHIC. 기획 총괄: GitHub 계정 `pierrvel` · 개발 총괄: Cho Ha Jin(`jokerboy0974`). 저작권 안내는 [`COPYRIGHT.md`](COPYRIGHT.md). 사이트 맨 아래와 이 저장소의 제작자 표시는 이어받은 뒤에도 남겨 둔다.

작성: 2026-12-18, 2026학년도 개발 담당. 이 저장소를 이어받는 사람이 **가장 먼저 읽는 문서**다.
나머지 문서는 맨 아래 "9. 문서 안내"에 있다.

## 0. 한눈에 보기

- **무엇:** 학교 빵 자판기 앞의 카메라 화면을 학생이 폰으로 보는 사이트. 학생은 QR을 찍어 `https://jaebbangsso.vercel.app/`에 들어가고, **보는 동안 1초마다 새 사진**을 본다. 사진은 남기지 않는다.
- **구성:** 라즈베리 파이 5(`shicberry`) + Logitech Brio 300 → 인터넷(HTTPS) → Vercel 사이트(함수) + Upstash Redis(최신 사진 1장과 설정).
- **2026-12-19 기준 상태:** 자판기 앞에 설치되어 있다. 사이트는 이 저장소의 `main`에서 배포된다. 같은 날 장치 토큰과 관리자 비밀번호를 새로 바꿨다. **파이는 오프라인이고 옛 토큰을 갖고 있어서, 켜서 인터넷에 붙여도 사진이 나오지 않는다.** 다시 쓰려면 파이를 인터넷에 붙인 뒤 2번의 "장치 토큰 바꾸기"를 처음부터 한다(Vercel에 저장된 토큰은 다시 볼 수 없으므로 새로 만든다). 파이 프로그램 `pi/jaebbangso.py`(앞 16자리 해시 `343fb7ad650b8281`).
- **운영 시간(관리 화면 설정):** 평일 08:00~16:45. 하루 송출 시간 상한 45분(무료 한도 때문). 1회 시청 60초, 하루 600초.

## 1. 계정과 소유

| 무엇 | 어디 | 비고 |
|---|---|---|
| 코드 (이 저장소) | GitHub 조직 `seohyun-h-shic`의 `jaebbangsso` | 2026-12-18부터 공식 저장소. **공개로 둔다**(Vercel 무료 플랜은 조직의 비공개 저장소를 배포하지 못한다고 알려져 있다) |
| 옛 저장소 | `jokerboy0974/jaebbangsso`(개인), `pierrvel/jaebbangso`(초기판) | 12-17까지의 기록. 새 작업은 하지 않는다 |
| 사이트 | Vercel 팀 `shicteam04`, 프로젝트 `jaebbangsso`, 지역 `icn1`(서울), Hobby(무료) | `main`에 올리면 자동 배포된다 |
| 저장소(데이터) | Upstash Redis(무료) | Vercel 프로젝트의 Storage에 있는 `upstash-kv-violet-ladder`(도쿄 `hnd1`, 2026-12-15 생성). **Upstash 계정이 따로 없고** Vercel 팀에 딸려 있다. 사용량은 그 화면의 "Open in Upstash"에서 본다 |
| 파이 원격 접속 | Raspberry Pi Connect, 동아리 계정 `shic04` | 원격 셸·화면 공유. 파이 이름 "Shicberry Pi 5" |
| 파이 | Raspberry Pi 5 8GB, Raspberry Pi OS 13(Trixie), 사용자 `shic` | 프로그램은 `~/jaebbangso/jaebbangso.py`, 사용자 단위 자동 실행(`systemctl --user … jaebbangso`) |

**이어받을 때 할 일**
1. GitHub 조직 `seohyun-h-shic`에 새 담당자를 관리자로 넣는다.
2. Vercel 팀 `shicteam04`과 Pi Connect `shic04`의 로그인 정보를 동아리 방식대로 넘겨받는다.
3. **Vercel에 이어진 GitHub 로그인을 동아리 계정 `shicteam04`로 바꾼다**(2026-12-19에 조직 `seohyun-h-shic`의 Owner로 넣었다). 2026-12-19 기준 Vercel 팀 계정에는 2026년 담당자의 개인 GitHub(`jokerboy0974`)가 이어져 있다. Vercel의 Account Settings → Authentication(로그인 연결)에서 바꾸고, 프로젝트의 Settings → Git에 `seohyun-h-shic/jaebbangsso`가 그대로 보이는지 확인한다. 이것을 바꾸기 전에 2026년 담당자를 조직에서 빼면 자동 배포가 멈출 수 있다.
4. Vercel 계정의 2단계 인증을 확인한다. 2026-12-19에 Vercel이 "2027-01-20까지 인증 앱을 설정하라"고 안내했다. 인증 앱과 복구 코드는 한 사람의 폰에만 두지 말고 다음 담당자에게 넘긴다.
5. 아래 "2. 비밀값"의 비밀번호를 **직접 만나서** 넘겨받고, 받은 뒤 관리자 비밀번호와 장치 토큰을 새로 바꾼다(절차는 2번).

## 2. 비밀값과 비밀번호

**어떤 비밀값도 이 저장소, 채팅, 사진, 프론트엔드 코드(`VITE_*`)에 넣지 않는다.** 저장소가 공개라서 한 번 올라가면 되돌릴 수 없다.

| 비밀값 | 있는 곳 | 넘기는 법 |
|---|---|---|
| Vercel 환경 변수 전부 | Vercel 프로젝트 → Settings → Environment Variables | Vercel 계정을 넘기면 함께 넘어간다 |
| 장치 토큰 `BREAD_DEVICE_TOKEN` | Vercel 환경 변수 + 파이의 `~/jaebbangso/jaebbangso-upload.env`(본인만 읽는 파일) | 넘기지 말고 새로 만든다(아래) |
| 관리 화면 아이디·비밀번호 | 비밀번호는 Vercel에 해시(`ADMIN_PASSWORD_HASH`)로만 있다 | 직접 전달하거나 새로 만든다(아래) |
| 파이 `shic`의 관리자(sudo) 비밀번호 | 담당자가 안다 | 직접 전달 |
| 학교 Wi-Fi 비밀번호(`G061_IoT_2.4G` 등) | 파이에 저장되어 있다. 학교 정보 담당 | 직접 전달 |

**Vercel 환경 변수(이름만)**

| 이름 | 뜻 |
|---|---|
| `BREAD_DEVICE_TOKEN` | 파이가 사진을 올릴 때 내는 열쇠 |
| `WATCH_TOKEN_SECRET` | 학생 시청권(쿠키) 서명용. 없으면 장치 토큰을 쓴다 |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` | 관리 화면 로그인 |
| `SITE_ORIGIN` | `https://jaebbangsso.vercel.app`. 다른 사이트에서 오는 요청을 막는다 |
| `KV_REST_API_URL`, `KV_REST_API_TOKEN` (또는 `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`) | Upstash Redis 연결. Vercel이 자동으로 넣는다. 함께 들어 있는 `KV_URL`, `REDIS_URL`은 코드에서 쓰지 않는다 |
| `CAMERA_ENABLED`, `CAMERA_ALWAYS_OPEN` | 비상용. 각각 `false`·`true`로 두면 관리 화면 설정보다 앞선다. 평소에는 두지 않는다 |

**관리자 비밀번호 바꾸기**
1. 이 저장소에서 `node scripts/hash-admin-password.mjs`를 실행하고 새 비밀번호를 입력한다. 해시 한 줄이 나온다.
2. Vercel의 `ADMIN_PASSWORD_HASH`를 그 값으로 바꾼다(필요하면 `ADMIN_USERNAME`도). 변수 줄의 ⋯ → **Rotate**로 바꾼다. Edit는 옛 값을 보여 주는 화면이라 이메일 인증을 요구한다.
3. Vercel에서 다시 배포(Redeploy)한다. 환경 변수는 다시 배포해야 적용된다.

**장치 토큰 바꾸기**
1. 긴 무작위 값을 만든다(예: `openssl rand -hex 32`). 화면 공유·채팅에 남기지 않는다.
2. Vercel의 `BREAD_DEVICE_TOKEN`을 ⋯ → **Rotate**로 바꾸고 다시 배포한다.
3. 파이에서 `python3 ~/jaebbangso/jaebbangso.py --set-upload`를 실행해 새 토큰을 입력하고 `systemctl --user restart jaebbangso`.
4. 학생 사이트에서 사진이 나오는지 본다. 2와 3 사이에는 사진이 끊긴다(운영 시간 밖에 한다).

## 3. 어떻게 돌아가는가

```
[파이 shicberry] --3초마다 "보는 사람 있나?"--> [Vercel /api/device/frame]
      |                                              |
      | 보는 사람이 있으면 1초에 사진 1장(HTTPS POST)  |-- Upstash Redis: 최신 사진 1장, 설정, 시청 상태
      v                                              v
                      [학생 폰] -- /api/status, /api/frame (1초마다) --> 사진
```

- 보는 사람이 없으면 파이는 사진을 올리지 않고 30초마다 살아 있다는 신호만 보낸다. 사이트의 사진은 3초 뒤 지워진다.
- 사이트가 닫혀 있으면(운영 시간 밖, 휴교일, 수업 시간, 카메라 공개 전원 끔) 파이가 1분 안에 카메라 장치를 끈다.
- 파이의 송출 콘솔(`http://127.0.0.1:8081`)은 파이 안에서만 열린다. Pi Connect 화면 공유로 파이의 브라우저에서 연다.
- 학생 화면에서 카메라 주소를 입력하거나 바꾸는 길은 **없다. 만들지 않는다.**

## 4. 저장소 안내

| 폴더 | 내용 |
|---|---|
| `api/` | Vercel 함수(학생용 `status`·`frame`·`watch`·`pause`, 파이용 `device/frame`, 관리용 `admin/*`). 테스트는 `api/tests` |
| `web-dashboard/` | 학생 사이트와 관리 화면(Vite). 빌드 결과는 `web-dashboard/dist` |
| `pi/` | **실제로 파이에서 도는 프로그램** `jaebbangso.py`와 자동 실행 파일, 설치 도구, 설명서, 테스트. 기록 문서에 나오는 `booth/`가 이 폴더다 |
| `pi/pusher/` | 예비 방식(빵 칸 수 판별용). 지금은 쓰지 않는다 |
| `poster/` | 부스 포스터 양식(브라우저에서 열어 이름을 적고 PDF로 저장). 학생 이름은 공개 저장소에 넣지 않는다 |
| `docs/records/` | 2026년 작업 기록(아래 9번) |
| `edge-pi/`, `legacy/`, `docs/SPEC.md` 등 | **옛 설계**(v4 이전, 변화 감지 송출기 등). 지금 구조가 아니다. 참고만 한다 |

## 5. 평소 운영

| 바꿀 것 | 하는 곳 |
|---|---|
| 운영 요일·시간, 휴교일, 카메라 공개 전원, 교시 시간표, 학교 안에서만 보기, 시청 시간, 하루 송출 시간, 화질·영역 | `https://jaebbangsso.vercel.app/admin` |
| 방송 시작·중지, 내보낼 영역, 상태 확인 | 파이의 송출 콘솔(Pi Connect 화면 공유) |
| 파이 상태 확인 | Pi Connect 원격 셸에서 `systemctl --user status jaebbangso` |

자세한 운영 설명은 `pi/MANUAL-INTERNET.md`(인터넷 송출)와 `pi/MANUAL.md`(파이·맥 준비)에 있다.

## 6. 고치고 배포하기

**사이트**
```bash
npm run test:api                           # API 테스트(외부 의존 없음)
npm --prefix web-dashboard ci && npm --prefix web-dashboard run build:public
git push origin main                       # Vercel이 자동으로 배포한다
```
- **운영 시간 중에는 배포하지 않는다.** 바뀌는 몇 초 사이에 연 화면이 멈춘 적이 있다(새로 고치면 풀린다).
- 실제 사이트에 시험 요청을 몰아 보내면 Vercel 방어막(`x-vercel-mitigated: challenge`, 403)이 그 주소를 약 20분 막는다. 시험은 로컬에서 하고, 실제 사이트에는 몇 번만 보낸다.
- 배포 확인은 GitHub 커밋 옆의 Vercel 상태(초록 체크)로 본다.

**파이 프로그램**
```bash
cd pi
python3 -m pip install opencv-python numpy   # QR 판독 테스트에만 필요(없으면 그 테스트만 건너뜀)
python3 -X utf8 -m unittest discover -s tests -v
```
파이에 올리는 순서: 새 파일을 `~/jaebbangso/jaebbangso.py.new`로 복사 → 해시 비교(`sha256sum`) → `python3 -m py_compile` → 이전 파일을 `.bak-…`로 남기고 교체 → `systemctl --user restart jaebbangso` → `active`인지 확인. 줄 끝은 LF(`console.cmd`만 CRLF)다.

## 7. 문제가 생겼을 때

| 증상 | 원인(2026년에 밝혀진 것) | 할 일 |
|---|---|---|
| 학생 사이트가 "연결 대기 중", Pi Connect에 파이가 오프라인 | 학교 Wi-Fi가 끊겼다 돌아와도 **파이가 스스로 다시 붙지 않는다.** 연결 실패 뒤 비밀번호 창을 띄우고, 아무도 답하지 않으면 그 Wi-Fi를 더는 시도하지 않는다(기록 6.35) | 현장에서 파이를 다시 켜거나, 키보드로 Wi-Fi를 다시 고른다. 근본 해결(자동 재연결 점검)은 아래 8번 |
| 아침에 Wi-Fi는 붙었는데 인터넷이 안 됨 | 학교 Wi-Fi가 주소(DHCP)를 한동안 거절한 적이 여러 번 있다(6.15, 6.28) | 기다리거나 다른 학교 Wi-Fi로 바꾼다. 파이에서 `journalctl -u NetworkManager \| grep dhcp4` |
| 사진이 몇 초씩 멈춤 | 학교망이 Vercel 서버 주소 하나(`216.198.79.3`)를 막는다. 파이 프로그램은 막힌 주소를 2초만 기다리고 10분 동안 뒤로 미룬다(6.32) | 파이 쪽은 이미 대응됨. 학교 정보 담당에게 차단 해제를 요청하는 것이 근본 해결 |
| 학교 Wi-Fi의 폰에서 "서비스 오류" | 같은 차단 주소에 걸린 것으로 추정(폰에서는 재 보지 않음) | 모바일 데이터로 열면 되는지 본다 |
| 여럿이 볼 때 1초·2초로 번갈아 옴 | 파이가 3초마다 묻느라 세 번째 사진이 조금 늦게 온다(6.34). 한 명일 때는 고쳤다 | 남은 과제 |
| 배포 직후 화면이 멈춤 | 배포가 바뀌는 순간 연 화면 | 새로 고침 |
| "오늘 보여 줄 시간을 다 썼어요" | 하루 송출 시간 상한 | 정상. `/admin`에서 늘릴 수 있지만 무료 한도(아래)를 본다 |

## 8. 남은 일과 내년에 할 만한 것

- **파이 Wi-Fi 자동 재연결 점검**(가장 급함): 2분마다 인터넷을 보고, 끊겨 있으면 저장된 학교 Wi-Fi에 `nmcli connection up`으로 직접 연결을 건다. 관리자 비밀번호가 필요하다. 2026년에는 설치하지 않았다.
- **무료 한도 확인:** Upstash 무료(명령 월 50만, 전송 월 10 GB)를 넘지 않는지 Upstash·Vercel 사용량 화면에서 한 달 치를 본다. 계산은 `docs/records/STABILITY-REPORT.md`. 결제 수단을 등록하지 않는다(유료로 넘어간다).
- **확인하지 못한 것:** 실제 여러 학생의 폰, 학교 Wi-Fi의 폰, 여러 명 동시 시청 때의 실제 간격.
- 여러 명이 볼 때의 1초·2초 번갈아 오기 해결.
- 빵 칸 수 자동 표시(옛 설계의 `pi/pusher/`, `edge-pi/vision.py`에 시도 흔적이 있다).

## 9. 문서 안내

| 문서 | 무엇 |
|---|---|
| `HANDOVER.md` | 이 문서 |
| `pi/README.md` | 파이 프로그램 설치·실행·콘솔·테스트 |
| `pi/MANUAL-INTERNET.md`, `pi/MANUAL.md` | 운영 설명서 |
| `docs/records/FINAL-PLAN.md`, `FINAL-SUMMARY.md` | 2026년 기획과 요약 |
| `docs/records/VERIFICATION.md` | 날짜별 검증·장애 기록(번호 6.x). **원인을 찾을 때 먼저 본다.** 공개본이라 집 Wi-Fi 이름 등 개인 정보는 지웠다 |
| `docs/records/STABILITY-REPORT.md` | 무료 한도·안정성 분석 |
| `docs/records/HANDOFF.md` | 작업 도중의 인수인계 메모(작업자·AI 도우미용). 0번이 가장 새 상태다 |

기록 문서 안의 경로 `booth/…`는 이 저장소의 `pi/…`, `docs/…`는 `docs/records/…`로 읽는다.

**지켜 온 원칙**
1. 학생 화면에서 카메라 URL을 입력·수정하거나 재연결 주소를 바꿀 수 있는 길을 만들지 않는다.
2. 관리자 비밀번호, API 시크릿, 터널 원본 주소를 프론트엔드 코드(`VITE_*`), HTML, `localStorage`, Git에 넣지 않는다.
3. 지난 기록과 지금 직접 확인한 결과를 구분해 적는다.
