# Watch냥

문서 버전 v1.3 · 최종 수정 2026-12-24

**밤새 지켜보고, 아침에 보고서 한 장으로 말합니다.**

보안·장애 로그를 모아 일일 보고서와 긴급 장애 조치 보고서 초안을 만들고, 사람이 검토·승인한 뒤 전달하는 서비스입니다. 매무새를 감시하는 별개 서비스이며, 매무새 코드는 포함하지 않습니다.

## 현재 상태

로그인하면 `/watch`에서 종합 현황을 볼 수 있습니다. 주요 화면은 `/api/watch` 경로를 통해 서비스 DB를 조회합니다. 서버는 계정의 업무 권한과 보고서별 배정을 확인합니다.

| 업무 | 구현 범위 |
| --- | --- |
| 로그·사건 조회 | 보안·인프라 담당자는 각자 맡은 영역의 로그, 사건·장애 상세, 처리 이력과 근거를 조회합니다. 관리자는 두 영역을 모두 볼 수 있습니다. |
| 일일 종합 보고서 | AI가 전날 로그를 요약하고, 서비스가 초안(000판)과 인용 근거를 함께 저장합니다. |
| 긴급 최종보 | 복구 성공 로그가 확인되면 사건 상세에서 AI 초안 생성을 요청할 수 있습니다. 해당 영역의 조회 권한과 보고서 작성 권한이 모두 필요합니다. |
| 보고서 목록 | 일일 종합·긴급 장애 조치 목록에서 제목을 누르면 상세 화면이 열립니다. 작성자 열에는 해당 버전을 저장한 사람의 이름을 표시합니다. 자동 생성한 초안은 ‘시스템’으로 표시합니다. |
| 검토·결재 | 작성자는 근거를 확인하고 수정본을 저장해 상신합니다. 배정된 1차 결재자는 2차 결재자에게 넘기거나, 전결권이 있으면 직접 최종 승인할 수 있습니다. 반려된 보고서는 보완 후 다시 상신합니다. |
| 권한·감사 | 관리자는 설정에서 계정별 업무 권한을 관리하고 보고서 버전·결재·권한 변경 이력을 조회합니다. 관리자도 결재하려면 해당 결재 권한과 배정이 필요합니다. |

## 풀스택 최종 산출물

1. [서비스 요구사항 정의서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/01-service-requirements.md) — 일일·긴급 보고 절차, 역할별 권한, 보고서 양식과 데이터 모델
2. [서비스 코드 저장소 안내서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/02-repository-guide.md) — GitHub 저장소 주소, 환경 설정, 실행 및 테스트 방법
3. [API 명세서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/03-api-specification.md) — 엔드포인트별 요청·응답 예시, 권한 조건, 보고서 상태 전이와 오류 코드

## 폴더

```
backend/    FastAPI. app/ (core, users, auth, audit, ... 공통 기반) + app/features/watch (와치냥)
frontend/   Next.js. src/app/watch (와치냥 화면), src/meerkit (로그인 등 공통 화면)
compose/    로컬 컨테이너 설정
```

## 로컬에서 테스트하기

DB 띄우기 (로컬은 로그·업무 테이블을 한 DB에 둡니다):

```bash
docker compose up -d db
```

전체를 컨테이너로 띄우려면 먼저 설정 파일을 만듭니다 (`compose/backend.env` 는 커밋되지 않습니다):

```bash
cp compose/backend.env.example compose/backend.env
docker compose --profile app up -d --build --wait
```

백엔드:

```bash
cd backend
cp .env.example .env   # 로컬 전용 예시 값입니다. 실제 비밀값은 넣지 마세요
uv sync
uv run alembic upgrade head
uv run pytest
uv run uvicorn app.main:app --reload
```

프론트엔드:

```bash
cd frontend
cp .env.example .env
npm ci
npm run lint
npm run build
npm run dev   # http://localhost:3000 → /watch
```

테스트 DB 이름은 `_test`로 끝나야 합니다 (`.env`의 `TEST_DATABASE_URL`).

## 로그인 후 원래 화면으로 돌아가기

`/watch`와 하위 화면에서 액세스 토큰이 없으면 먼저 세션 복원을 확인합니다. 세션을 복원할 수 없으면 `/login`으로 이동합니다. 로그인에 성공하면 처음 요청한 화면으로 돌아가며 검색 조건과 페이지 내 위치(`#`)를 유지합니다. 화면별 접근 권한은 로그인한 계정을 기준으로 확인합니다.

`/login`에 직접 접속하거나 복귀 주소가 `/watch`와 그 하위 경로를 벗어나면 로그인 후 종합 현황(`/watch`)을 엽니다.

## 알려진 임시 사항

- **운영 로그 연동** — `POST /api/ops/notifications`에서 서명된 OPS 장애 알림을 받아 `event_id`별로 한 번만 저장합니다. 통합 API를 통한 원본 로그·상세 근거 자동 수집은 아직 연결되지 않았습니다. 현재는 서비스 DB의 `wn_log`에 미리 적재된 로그와 사건 정보(`wn_log.incident`)를 조회합니다.
- **일일 보고서 실행** — 운영 환경에서는 OpenAI를 설정하고 웹 서버와 별도로 일일 보고서 워커를 실행해야 합니다. 전날 발생한 로그 중 원본 시스템이 다음 날 오전 8시 30분(KST)까지 수신한 기록을 `wn_log`에서 읽습니다.
- **로컬 데이터** — 로컬 환경에서 `WATCH_LOG_DATASET`의 기본값은 `demo`입니다. 기본 화면(`/watch`)은 DB를 조회하고, 비교용 시안(`/watch/home2`)은 고정 예시 데이터를 사용합니다.
- **보고서 전달** — 권한이 있는 사용자는 서비스에서 최종 승인본을 열람하고 PDF로 내려받을 수 있습니다. 이메일이나 Discord로 보고서를 발송하는 기능은 아직 제공하지 않습니다.

## 변경 이력

- 2026-12-24 · v1.3 · 변경 · 두 보고서 목록에서 제목 링크를 유지하고 별도 상세 조회 링크를 작성자 열로 바꿨습니다.
- 2026-12-24 · v1.2 · 변경 · 세션을 복원할 수 없으면 로그인 페이지로 이동하고 인증 후 원래 요청한 화면으로 돌아가도록 변경했습니다.
