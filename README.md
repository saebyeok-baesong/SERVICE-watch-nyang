# Watch냥

문서 버전 v1.7 · 최종 수정 2026-12-25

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

| 경로 | 역할 |
| --- | --- |
| [backend/app](backend/app/) | FastAPI 진입점(`main.py`), API 등록(`api.py`), 인증·계정·감사·LLM 공통 기능 |
| [backend/app/features/watch](backend/app/features/watch/) | 보안 이벤트 처리, 웹훅, OPS 장애 알림 수신 |
| [backend/app/features/watch_demo](backend/app/features/watch_demo/) | 종합 현황과 로그 조회, 계정별 업무 권한 관리. 운영 API에서도 사용하는 모듈입니다. |
| [backend/app/features/watch_reports](backend/app/features/watch_reports/) | 사건 상세, AI 초안, 인용 근거, 버전·결재·감사 이력, 승인본 PDF, 일일 보고서 워커 |
| [backend/alembic](backend/alembic/) · [backend/tests](backend/tests/) | PostgreSQL 스키마 변경 이력과 백엔드 테스트 |
| [backend/local_demo](backend/local_demo/) | 시범 데이터 이관·정리 도구. 일반 로컬 실행과 별개이며 [시범운영 절차서](backend/docs/watchnyang-trial-runbook.md)를 따릅니다. |
| [frontend/src/app/watch](frontend/src/app/watch/) | Next.js 종합 현황, 로그, 사건·장애 상세, 보고서, 관리자 설정 화면 |
| [frontend/src/app/login](frontend/src/app/login/) · [frontend/src/meerkit](frontend/src/meerkit/) · [frontend/tests](frontend/tests/) | 로그인과 원래 화면 복귀, 공통 인증·API 클라이언트, 복귀 경로 테스트 |
| [docker-compose.yml](docker-compose.yml) · [compose](compose/) | 로컬 PostgreSQL, 전체 앱 실행 구성, 컨테이너 환경 변수 예시와 Nginx 설정 |

## 로컬에서 테스트하기

각 터미널은 저장소 루트에서 시작합니다. Docker와 Compose가 필요합니다. 아래 두 방식 중 하나를 선택하세요. 기존 설정 파일은 유지하고, 예시 값은 로컬에서만 사용하세요. `.env`와 `compose/backend.env`는 커밋하지 않습니다.

| 실행 방식 | 웹 주소 | 설정 파일 | 기본 DB |
| --- | --- | --- | --- |
| 전체 컨테이너 실행 | [localhost:8080/watch](http://localhost:8080/watch) | `compose/backend.env` | `starter` |
| DB만 컨테이너로 실행 | [localhost:3000/watch](http://localhost:3000/watch) | `backend/.env`, `frontend/.env` | `watchnyang_service` |

### A. 전체 컨테이너 실행

```bash
test -f compose/backend.env || cp compose/backend.env.example compose/backend.env
docker compose --profile app up -d --build --wait
```

`migrate`가 DB 마이그레이션과 초기 관리자 생성을 마치면 API가 시작됩니다. Nginx가 웹과 API 요청을 각 컨테이너로 전달합니다. 로컬 테스트 메일은 [Mailpit](http://localhost:8025)에서 확인할 수 있습니다.

### B. DB만 컨테이너로 실행

Python 3.12와 uv, Node.js와 npm을 준비합니다. 아래 명령은 Node.js 24에서 확인했으며 프론트엔드 CI는 Node.js 22를 사용합니다.

**1. 환경 파일과 PostgreSQL 17 준비**

```bash
test -f backend/.env || cp backend/.env.example backend/.env
test -f frontend/.env || cp frontend/.env.example frontend/.env
docker compose up -d --wait db
```

Compose는 처음에 `starter` DB를 만듭니다. 백엔드 예시 설정이 가리키는 `watchnyang_service`가 없을 때만 아래 명령을 한 번 실행하세요.

```bash
docker compose exec -T db createdb -U starter watchnyang_service
```

`backend/.env`에서 `DATABASE_URL`은 개발 DB, `TEST_DATABASE_URL`은 별도 테스트 DB(`watchnyang_service_test`)를 가리켜야 합니다. `DB_PORT`로 기본 포트 5432를 바꾸면 두 주소의 포트도 맞추세요.

**2. 터미널 1에서 백엔드 실행**

```bash
cd backend
uv sync --locked
uv run alembic upgrade head
uv run python -m app.users.seed
uv run uvicorn app.main:app --reload
```

**3. 터미널 2에서 프론트엔드 실행**

```bash
cd frontend
npm ci
npm run dev
```

기본 설정에서는 Next.js가 `/api` 요청을 `frontend/.env`의 `API_PROXY_TARGET`(`http://localhost:8000`)으로 전달합니다.

### 실행 확인과 로그인

두 방식 모두 기본 API 포트는 8000입니다. [Swagger UI](http://localhost:8000/docs)에서 API 목록을 확인할 수 있습니다.

```bash
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/health/ready
```

- `/health`는 API가 실행 중이면 `{"status":"ok"}`를 반환합니다. 설정에 따라 커밋 정보가 추가됩니다.
- `/health/ready`는 DB 연결까지 확인하고 `{"status":"ok","database":"ok"}`를 반환합니다.
- 위 표의 웹 주소를 열고 해당 백엔드 설정 파일의 `SEED_ADMIN_USER_ID`와 `SEED_ADMIN_PASSWORD`로 로그인하세요. 관리자 생성 명령을 다시 실행해도 기존 계정의 비밀번호는 바뀌지 않습니다.
- 새 DB에는 로그와 보고서가 자동으로 채워지지 않습니다. `WATCH_LOG_DATASET=demo`는 이미 저장된 시범 데이터를 조회하는 설정입니다.
- 서버 실행과 로그인에는 OpenAI 키가 필요하지 않습니다. 실제 AI 초안을 생성하려면 근거 데이터와 함께 백엔드에 `LLM_PROVIDER=openai`와 `OPENAI_API_KEY`를 설정하세요. 방식 A는 루트 `.env` 또는 셸에서 두 값을 읽고, 방식 B는 `backend/.env`에서 읽습니다.

### 자동 테스트와 빌드

방식 B의 의존성 설치와 DB 준비를 마친 뒤 실행하세요. pytest는 이름이 `_test`로 끝나는 전용 DB에 마이그레이션을 적용합니다. DB가 없으면 먼저 생성을 시도합니다.

```bash
(cd backend && uv run ruff check . && uv run pytest)
(cd frontend && npm test)
(cd frontend && npm run lint && npm run build)
```

## ECR 이미지 빌드와 게시

[image 워크플로](.github/workflows/image.yml)는 PR, `main` 푸시, 수동 실행 시 백엔드(`ops-web-api`)와 프론트엔드(`ops-web`)를 `linux/arm64`로 빌드합니다. PR과 `main` 이외의 브랜치에서는 빌드만 확인합니다.

1. 인프라 팀이 두 ECR 저장소를 준비하면 전달받은 와치냥 전용 역할 ARN을 GitHub 저장소의 **Settings → Secrets and variables → Actions → Variables**에 `AWS_ECR_PUSH_ROLE_ARN`으로 등록합니다. 값이 없으면 `main`에서도 빌드만 합니다.
2. 변수를 등록한 뒤 `main`에 푸시하거나 **Actions → image → Run workflow**에서 `main`을 선택합니다. 워크플로는 OIDC로 인증하고 서울 리전 ECR에 커밋 SHA를 태그로 사용해 두 이미지를 올립니다.
3. 실행 요약에서 `ops-web-api`와 `ops-web`의 `@sha256:…` 주소를 모두 확인합니다. 이미 게시한 태그는 덮어쓸 수 없습니다. 클러스터 배포와 DB 마이그레이션은 인프라 팀이 별도로 진행합니다.

## 로그인 후 원래 화면으로 돌아가기

`/watch`와 하위 화면에서 액세스 토큰이 없으면 먼저 세션 복원을 확인합니다. 세션을 복원할 수 없으면 `/login`으로 이동합니다. 로그인에 성공하면 처음 요청한 화면으로 돌아가며 검색 조건과 페이지 내 위치(`#`)를 유지합니다. 화면별 접근 권한은 로그인한 계정을 기준으로 확인합니다.

`/login`에 직접 접속하거나 복귀 주소가 `/watch`와 그 하위 경로를 벗어나면 로그인 후 종합 현황(`/watch`)을 엽니다.

## 통합 API 조회와 일일 지표

와치냥 백엔드만 [OPS 조회 API](https://github.com/saebyeok-baesong/SERVICE-watch-nyang/issues/5)를 호출합니다. 백엔드 환경 변수 `OPS_API_BASE_URL`은 클러스터에서는 `http://ops-api.watchnyang.svc:8000`, 외부 개발 환경에서는 인프라 팀이 IP를 허용한 경우에만 `https://ops-api.watchnyang.click`을 사용합니다. 인프라 팀이 발급한 fullstack 토큰은 서버의 `OPS_API_FULLSTACK_TOKEN`에만 설정합니다. 미설정 및 조회 실패 시 오류를 표시합니다.

- **운영 지표**에서 최근 1시간과 24시간의 요청 수, 5xx 건수와 비율, 로그인 실패 건수를 확인합니다. 화면을 열어 두면 1분마다 갱신하고 백엔드 프로세스가 같은 조회를 공유합니다. 로그인 실패 건수는 로그인 요청의 401 응답 수입니다. 연속 실패 탐지 이벤트는 별도로 조회합니다.
- **로그**에서 기존 저장 기록과 통합 API 조회를 구분합니다. 인프라 담당자는 서비스 로그·트레이스·인프라 이벤트와 장애를, 보안 담당자는 보안 이벤트를 볼 수 있습니다. 관리자는 두 영역을 봅니다. 원문에 가까운 항목은 조회 기록 저장이 성공한 후 허용된 필드만 반환합니다.
- **일일 보고**에 쓸 전날 지표는 마이그레이션 후 별도 워커에서 `uv run python -m app.features.ops.daily --watch`로 매일 00:10 KST에 수집합니다. 외부 스케줄러는 같은 시각에 `--once`를 사용합니다. 전날 00시부터 다음 날 00시 직전까지의 시간별 요약을 `wn_log.daily_http_summary`에 한 번만 저장합니다. 기존 08:30 KST 보고서 워커는 운영 데이터와 통합 API를 사용하는 경우 저장된 지표를 인용하고, 원본 수신 시각을 기준으로 전날 이벤트를 조회합니다. 웹 프로세스가 수집이나 분석을 시작하지 않습니다.
- 보고서에서 여는 통합 API의 장애·경로별 트레이스는 조회 시점의 참고 자료입니다. 기존 보고서 본문과 승인 기록을 바꾸지 않습니다. [지표](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/contracts/metrics-summary.md)와 [로그·이벤트](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/contracts/events-logs-read.md)의 시간은 화면에서 한국 시각으로 표시합니다.

### 일일 보고서의 수집 결과 판정

| 수집 결과 | 종합 현황 | 일일 보고서 |
| --- | --- | --- |
| 통합 API에서 전날 이벤트를 마지막 페이지까지 확인했고 보안·인프라 중 한쪽 또는 양쪽이 0건 | 해당 영역에 조회 완료 · 0건 표시 | 0건인 영역의 집계 지표를 근거로 남기고 000판을 생성합니다. 이벤트가 0건이라는 사실만으로 무장애나 안전을 단정하지 않습니다. |
| 운영 연동에 필요한 전날 HTTP 지표 누락, OPS 오류, 페이지 누락 또는 저장 실패 | 조회 실패 | 부분 수집 결과로 초안을 생성하지 않습니다. |
| 시범 데이터 또는 OPS 미연동 환경에서 기존 기록만 읽었고 해당 영역의 수집 완료를 확인할 수 없음 | 확인 필요 | 빈 DB를 정상 수집으로 간주하지 않고 생성을 보류합니다. |

## 알려진 임시 사항

- **운영 로그 연동** — `POST /api/ops/notifications`에서 서명된 OPS 장애 알림을 받아 `event_id`별로 한 번만 저장합니다. 기존 사건·보고서 화면은 서비스 DB의 기록을 유지합니다. 클러스터 배포와 내부 주소 통신은 인프라 환경에서 별도 확인합니다.
- **일일 보고서 실행** — 운영 환경에서는 OpenAI를 설정하고 웹 서버와 별도로 일일 보고서 워커를 실행해야 합니다. 전날 발생한 로그 중 원본 시스템이 다음 날 오전 8시 30분(KST)까지 수신한 기록을 `wn_log`에서 읽습니다.
- **로컬 데이터** — 로컬 환경에서 `WATCH_LOG_DATASET`의 기본값은 `demo`입니다. 기본 화면(`/watch`)은 DB를 조회하고, 비교용 시안(`/watch/home2`)은 고정 예시 데이터를 사용합니다.
- **보고서 전달** — 권한이 있는 사용자는 서비스에서 최종 승인본을 열람하고 PDF로 내려받을 수 있습니다. 이메일이나 Discord로 보고서를 발송하는 기능은 아직 제공하지 않습니다.

## 변경 이력

- 2026-12-25 · v1.7 · 변경 · 일일 보고서와 종합 현황에서 수집이 끝난 0건, 수집 실패, 완료 여부 미확인을 구분합니다.
- 2026-12-25 · v1.6 · 보완 · 이슈 #5의 통합 API 조회 권한과 00:10 지표 저장 및 08:30 보고서 처리 절차를 추가했습니다.
- 2026-12-24 · v1.5 · 보완 · 인프라 요청 #18에 따라 ARM64 이미지 빌드, ECR 게시 조건과 두 이미지의 digest 확인 절차를 추가했습니다.
- 2026-12-24 · v1.4 · 보완 · 현재 폴더 구조를 반영하고 실행 방식별 DB 준비, 관리자 로그인, 상태 확인과 테스트 절차를 정리했습니다.
- 2026-12-24 · v1.3 · 변경 · 두 보고서 목록에서 제목 링크를 유지하고 별도 상세 조회 링크를 작성자 열로 바꿨습니다.
- 2026-12-24 · v1.2 · 변경 · 세션을 복원할 수 없으면 로그인 페이지로 이동하고 인증 후 원래 요청한 화면으로 돌아가도록 변경했습니다.
