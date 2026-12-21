# Watch냥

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

## 로그인 없이 화면 확인 (개발 전용)

개발 중에는 로그인 없이 로그·홈3·보고서 화면을 볼 수 있습니다. 조회 전용 서버(`backend/local_demo/preview.py`, 127.0.0.1:8002)를 띄우고,
프런트엔드를 `NEXT_PUBLIC_WATCH_LOCAL_READ_ONLY=1 API_PROXY_TARGET=http://127.0.0.1:8002 npm run dev -- -p 3001` 로 실행합니다 (자세한 순서는 `backend/local_demo/README.md`).
로그인·권한 흐름을 시험할 때는 이 환경 변수 없이 `npm run dev` 로 띄웁니다.

## 운영 반영 전 권한 체크 (필수)

- [ ] `NEXT_PUBLIC_WATCH_LOCAL_READ_ONLY` 가 배포 설정·이미지·CI 어디에도 없다 (`frontend/src/app/watch/_components/readAccess.ts` 의 `localReadOnlyPreview` 가 `false` 가 되는지 확인)
- [ ] `local_demo/preview.py` 를 운영에서 실행하지 않는다 (`APP_ENV=local` 일 때만 `/watch-demo` 라우터가 등록됨, `backend/app/api.py`)
- [ ] 로그 조회는 관리자 권한(`require_admin`), 보고서 조회는 로그인(`require_login`)이 걸려 있다. 운영 빌드에서 로그인 없이 `/api/watch-demo/*` 가 열리지 않는다
- [ ] 로그인하지 않은 상태와 일반 계정으로 `/watch/logs`, `/watch/home3`, `/watch/reports/local/*` 를 열어 제한되는지 직접 확인한다
- [ ] 원문 조회에는 권한 검증과 감사 로그가 함께 남는다 (CLAUDE.md 핵심 원칙 3)

## 알려진 임시 사항

- 역할 4개(MASTER/OWNER/VIEWER/WRITER)는 원본에서 가져온 로컬 테스트용입니다. 와치냥 전용 역할로 교체해야 합니다.
- 사건(`sec_incident_*`) 테이블은 이 저장소에 없습니다.
- 와치냥 로그 테이블(RDS ops의 `sec_event`, `inf_service_event`)은 통합 API로 읽을 예정이며 아직 연결하지 않았습니다.
