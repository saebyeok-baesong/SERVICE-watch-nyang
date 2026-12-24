# Watch냥

**밤새 지켜보고, 아침에 보고서 한 장으로 말합니다.**

보안·장애 로그를 모아 일일 보고서와 긴급 장애 조치 보고서 초안을 만들고, 사람이 검토·승인한 뒤 전달하는 서비스입니다. 매무새를 감시하는 별개 서비스이며, 매무새 코드는 포함하지 않습니다.

> 현재 상태: 프론트 화면(`/watch`)은 목업 데이터로 동작하고, 백엔드는 로그인·감사 로그 등 공통 기반만 있습니다. 와치냥 API, 통합 API 연결, 와치냥 전용 역할은 **추후 업데이트**입니다.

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

## 알려진 임시 사항

- 역할 4개(MASTER/OWNER/VIEWER/WRITER)는 원본에서 가져온 로컬 테스트용입니다. 와치냥 전용 역할로 교체해야 합니다.
- 사건(`sec_incident_*`) 테이블은 이 저장소에 없습니다.
- 와치냥 로그 테이블(RDS ops의 `sec_event`, `inf_service_event`)은 통합 API로 읽을 예정이며 아직 연결하지 않았습니다.
