# 재빵소 · 동아리 SHIC 교내 빵 자판기 실시간 확인 서비스

> 갓 구운 빵 말고, 갓 확인한 빵.

학교 빵 자판기 앞의 라즈베리 파이 카메라가, **누군가 보고 있을 때만** 1초에 사진 1장을 사이트로 올립니다.
학생은 QR을 찍어 로그인 없이 폰으로 자판기 안을 확인합니다. 지난 사진은 바로 지워집니다.

- 학생 사이트: <https://jaebbangsso.vercel.app/>
- 관리 화면: `/admin` (담당자 전용)

**이어받는 사람은 [`HANDOVER.md`](HANDOVER.md)부터 읽으십시오.** 계정, 비밀값을 넘기는 법, 운영, 배포, 장애 대응, 남은 일이 모두 거기 있습니다.

## 구성

| 부분 | 기술 | 위치 |
|---|---|---|
| 카메라 | Raspberry Pi 5 + Logitech Brio 300, Python 표준 라이브러리 | [`pi/`](pi/) |
| 사이트·API | Vercel 함수(Node 22), Vite 정적 화면 | [`api/`](api/), [`web-dashboard/`](web-dashboard/) |
| 데이터 | Upstash Redis(최신 사진 1장, 설정, 시청 상태) | Vercel 환경 변수로 연결 |
| 부스 포스터 | HTML 양식 | [`poster/`](poster/) |
| 2026년 기록 | 기획, 검증, 안정성 분석 | [`docs/records/`](docs/records/) |

`edge-pi/`, `legacy/`, `docs/SPEC.md`, `docs/AGENT_PROMPT.md`는 지금 구조 이전의 설계입니다. 참고만 하십시오.

## 테스트와 빌드

```bash
npm run test:api                                        # 사이트 API
npm --prefix web-dashboard ci && npm --prefix web-dashboard run build:public
cd pi && python3 -X utf8 -m unittest discover -s tests -v   # 파이 프로그램
```

`main`에 올리면 Vercel(팀 `shicteam04`)이 자동으로 배포합니다. 운영 시간(평일 08:00~16:45)에는 배포하지 않습니다.

## 지키는 것

1. 학생 화면에서 카메라 URL을 입력·수정하거나 재연결 주소를 바꿀 수 있는 길을 만들지 않습니다.
2. 관리자 비밀번호, API 시크릿, 장치 토큰을 코드(`VITE_*` 포함), HTML, `localStorage`, Git에 넣지 않습니다. 이 저장소는 공개입니다.
3. 학생의 이름·학번 같은 개인 정보를 본인 동의 없이 저장소에 올리지 않습니다.

## 제작자와 저작권

**© 2026 Cho Ha Jin 외, 서현고등학교(Seohyun High School)** · 동아리 SHIC

- 기획 총괄: `pierrvel`
- 개발 총괄: Cho Ha Jin (`jokerboy0974`)

자세한 내용은 [`COPYRIGHT.md`](COPYRIGHT.md)에 있습니다.
