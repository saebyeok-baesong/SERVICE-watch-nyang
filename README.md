# Watch냥

문서 버전 v1.2 · 최종 수정 2026-12-24

**밤새 지켜보고, 아침에 보고서 한 장으로 말합니다.**

보안·장애 로그를 모아 일일 보고서와 긴급 장애 조치 보고서 초안을 만들고, 사람이 검토·승인한 뒤 전달하는 서비스입니다. 매무새를 감시하는 별개 서비스이며, 매무새 코드는 포함하지 않습니다.

> 현재 상태: 프론트 화면(`/watch`)은 목업 데이터로 동작하고, 백엔드는 로그인·감사 로그 등 공통 기반만 있습니다. 와치냥 API, 통합 API 연결, 와치냥 전용 역할은 **추후 업데이트**입니다.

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

- 역할 4개(MASTER/OWNER/VIEWER/WRITER)는 원본에서 가져온 로컬 테스트용입니다. 와치냥 전용 역할로 교체해야 합니다.
- 사건(`sec_incident_*`) 테이블은 이 저장소에 없습니다.
- 와치냥 로그 테이블(RDS ops의 `sec_event`, `inf_service_event`)은 통합 API로 읽을 예정이며 아직 연결하지 않았습니다.

## 변경 이력

- 2026-12-24 · v1.2 · 변경 · 세션을 복원할 수 없으면 로그인 페이지로 이동하고 인증 후 원래 요청한 화면으로 돌아가도록 변경했습니다.
