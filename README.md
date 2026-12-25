# Watch냥

문서 버전 v1.13 · 최종 수정 2026-12-26

**밤새 지켜보고, 아침에 보고서 한 장으로 말합니다.**

Watch냥은 매무새와 별도로 운영하는 보고 서비스입니다. AI가 매무새의 보안·인프라 기록을 바탕으로 일일 종합 보고서와 긴급 장애 조치 보고서 초안을 만듭니다. 담당자가 근거를 검토하고 결재를 요청하면, 최종 승인 후 권한이 있는 사용자가 승인본을 열람하거나 PDF로 내려받을 수 있습니다.

## 현재 상태

전날 HTTP 지표를 저장하는 **00:10 워커**와 일일 보고서 초안을 만드는 **08:30 워커**를 구현했습니다. 2026-12-25 기준 시연 웹에서 일일 지표 조회를 확인했습니다. 별도 운영 DB 적용과 워커 자동 실행은 아직 확인되지 않았습니다. [인프라 요청 #169](https://github.com/saebyeok-baesong/INFRA-watch-nyang/issues/169)에서 진행 상황을 확인할 수 있습니다.

[로컬 실행](#로컬에서-테스트하기) · [통합 API 조회](#통합-api-조회와-일일-지표) · [워커 실행 조건](#전날-지표-저장과-일일-보고서-생성) · [수집 결과 판정](#일일-보고서의-수집-결과-판정)

로그인 후 서버가 업무 권한과 보고서별 배정을 확인합니다. 종합 현황·로그·보고서 목록·설정은 운영 지표 화면과 같은 최대 너비(1,250px)로 본문을 가운데 정렬합니다.

| 업무 | 구현 범위 |
| --- | --- |
| 종합 현황 · `/watch` | 한국 시간으로 어제를 기준으로 통합 API의 운영 지표와 장애·보안 요약, 와치냥의 수집 결과와 사건·보고서 진행 상태를 확인합니다. 이전부터 진행 중인 사건과 미처리 보고서, 본인에게 배정된 일도 표시합니다. |
| 운영 지표 · `/watch/operations` | 최근 1시간·24시간의 요청 수와 오류율을 조회합니다. **일일 요약**에서 날짜별 저장 지표와 권한에 따른 장애·트레이스·보안 요약을 확인합니다. |
| 로그·사건 · `/watch/logs` | 저장 기록과 통합 API 조회를 구분합니다. 보안·인프라 담당자는 담당 영역의 로그와 사건을, 관리자는 두 영역을 조회합니다. |
| 일일 종합 보고서 | 수집을 마치면 AI가 전날 기록을 요약하고 서버가 000판과 인용 근거를 함께 저장합니다. 보안·인프라 중 한쪽 또는 양쪽이 0건이어도 수집 완료가 확인되면 초안을 만듭니다. |
| 긴급 최종보 | 복구 성공 로그가 확인되면 사건 상세에서 AI 초안 생성을 요청할 수 있습니다. 해당 영역의 조회 권한과 보고서 작성 권한이 모두 필요합니다. |
| 보고서 목록 · `/watch/reports` | 일일 종합·긴급 장애 조치 목록에서 제목을 누르면 상세 화면이 열립니다. 작성자 열에는 해당 판을 저장한 사람의 이름이 표시됩니다. 자동 생성한 초안의 작성자는 ‘시스템’입니다. 상단 **최종 승인본**에서 승인된 판을 확인합니다. |
| 최종 승인본 | 최근 승인된 3건을 먼저 표시합니다. ‘전체보기’를 누르면 같은 화면에서 승인일(오늘 포함 최근 7일, KST), 보고서 종류, 제목으로 검색할 수 있습니다. ‘접기’를 누르면 최근 3건으로 돌아갑니다. PDF 권한이 있는 사용자는 승인한 판을 미리 보거나 내려받을 수 있으며 두 작업은 감사 기록에서 구분합니다. |
| 인용 근거 | 보고서의 ‘자세히 보기’로 조회 가능한 근거 상세를 한 번에 펼치고 접습니다. PDF 미리보기와 다운로드에서 인용 근거는 본문과 별첨의 길이에 관계없이 새 페이지에서 시작합니다. 승인된 인용 번호와 요약을 유지하고, 열람 가능한 마스킹된 근거 상세를 조회 시점이 표시된 참고 정보로 함께 출력합니다. |
| 검토·결재 | 작성자는 근거를 확인하고 수정본을 저장해 상신합니다. 배정된 1차 결재자는 2차 결재자에게 넘기거나, 전결권이 있으면 직접 최종 승인할 수 있습니다. 반려된 보고서는 보완 후 다시 상신합니다. |
| 권한·감사 · `/watch/settings` | 관리자는 설정에서 계정별 업무 권한을 관리하고 보고서 버전·결재·권한 변경 이력을 조회합니다. 관리자도 결재하려면 해당 결재 권한과 배정이 필요합니다. |

## 풀스택 최종 산출물

1. [서비스 요구사항 정의서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/01-service-requirements.md) — 보고 절차와 권한, 수집 결과 판정, 데이터 모델
2. [서비스 코드 저장소 안내서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/02-repository-guide.md) — 로컬 실행, 화면 실습, 워커 설정과 배포 확인 절차
3. [API 명세서](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/03-api-specification.md) · [OpenAPI JSON](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/deliverables/fullstack/assets/openapi.json) — 통합 API 조회 8개를 포함한 공통 작업 68개, 요청·응답, 권한과 오류 코드

## 폴더

| 경로 | 역할 |
| --- | --- |
| [backend/app](backend/app/) | FastAPI 진입점(`main.py`), API 등록(`api.py`), 인증·계정·감사·LLM 공통 기능 |
| [backend/app/features/watch](backend/app/features/watch/) | 보안 이벤트 처리, 웹훅, OPS 장애 알림 수신 |
| [backend/app/features/ops](backend/app/features/ops/) | 통합 API 조회·권한 검증, 전날 HTTP 지표 저장, 보고서용 이벤트 수집 |
| [backend/app/features/watch_demo](backend/app/features/watch_demo/) | 종합 현황과 로그 조회, 계정별 업무 권한 관리. 운영 API에서도 사용하는 모듈입니다. |
| [backend/app/features/watch_reports](backend/app/features/watch_reports/) | 사건 상세, AI 초안, 인용 근거, 버전·결재·감사 이력, 승인본 PDF, 일일 보고서 워커 |
| [backend/alembic](backend/alembic/) · [backend/tests](backend/tests/) | PostgreSQL 스키마 변경 이력과 백엔드 테스트 |
| [backend/local_demo](backend/local_demo/) | 시범 데이터 이관·정리 도구. 일반 로컬 실행과 별개이며 [시범운영 절차서](backend/docs/watchnyang-trial-runbook.md)를 따릅니다. |
| [frontend/src/app/watch](frontend/src/app/watch/) | Next.js 종합 현황, [운영 지표](frontend/src/app/watch/operations/), 로그, 사건·장애 상세, 보고서, 관리자 설정 화면 |
| [frontend/src/app/login](frontend/src/app/login/) · [frontend/src/meerkit](frontend/src/meerkit/) · [frontend/tests](frontend/tests/) | 로그인과 원래 화면 복귀, 공통 인증·API 클라이언트, 로그인 복귀와 OPS 응답 처리 테스트 |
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
- 서버 실행과 로그인에는 OpenAI 키가 필요하지 않습니다. 실제 AI 초안 생성에는 근거 데이터와 `LLM_PROVIDER=openai`, `OPENAI_API_KEY`가 필요합니다. 방식 A는 루트 `.env` 또는 셸에서 두 값을 읽고, 방식 B는 `backend/.env`에서 읽습니다. OpenAI 호환 서버를 사용할 때는 백엔드에 `LLM_BASE_URL`과 `LLM_MODEL`도 지정하세요.

### 자동 테스트와 빌드

방식 B의 의존성 설치와 DB 준비를 마친 뒤 실행하세요. pytest는 이름이 `_test`로 끝나는 전용 DB에 마이그레이션을 적용합니다. DB가 없으면 먼저 생성을 시도합니다.

```bash
(cd backend && uv run ruff check . && uv run pytest)
(cd frontend && npm test)
(cd frontend && npm run lint && npm run build)
```

**일일 보고서 관련 테스트**는 실제 운영 워커를 실행하지 않고 OPS 조회, 수집 마감, 정상 0건과 실패 구분, 재시도 및 중복 생성 방지를 확인합니다.

```bash
(cd backend && uv run pytest -q tests/features/test_ops_reads.py tests/features/test_daily_scheduler.py tests/features/test_dashboard.py)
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

백엔드는 [조회 경로 8개](backend/app/features/ops/router.py)를 `/api/watch/ops` 아래에 제공합니다. 브라우저는 와치냥 API를 호출하고, 서버가 [OPS](https://github.com/saebyeok-baesong/SERVICE-watch-nyang/issues/5)에 필요한 자료를 요청합니다. `OPS_API_BASE_URL`은 클러스터에서 `http://ops-api.watchnyang.svc:8000`, 인프라 팀이 IP를 허용한 외부 개발 환경에서 `https://ops-api.watchnyang.click`을 사용합니다. 발급받은 토큰은 서버의 `OPS_API_FULLSTACK_TOKEN`에만 설정합니다. 실시간 조회가 실패하면 화면에 오류를 표시합니다.

- **종합 현황**의 운영 기준일은 `GET /api/watch/dashboard/overview`의 `target_date`입니다. 한국 시간으로 자정이 지나면 다음 갱신 때 기준일이 바뀝니다. 08:30 수집 전에도 어제 날짜를 유지합니다. 시연 데이터 설정에서는 운영 수집·사건·보고서·할 일의 연동 상태를 안내하고 시연 기록을 표시하지 않습니다. 운영 보고서는 조회 권한이 있는 판의 인용 출처가 모두 `wn_log`인 경우에 표시합니다.
- **종합 현황 → 사건·장애**는 `GET /api/watch/dashboard/ops-incidents?day=YYYY-MM-DD`로 권한에 따라 통합 API의 일일 요약을 읽습니다. 인프라는 기준일에 시작한 경보의 해소 시각으로 진행 중과 해소를 구분합니다. 보안 신규 건수는 전날 09시부터 기준일 09시까지의 요약입니다. 와치냥에 등록된 진행 중·기준일 완료 사건은 별도로 조회하며 통합 API 건수와 합산하지 않습니다. **인프라 장애**를 누르면 같은 날짜의 일일 요약을 엽니다. 종합 현황에서는 트레이스를 요청하지 않습니다.
- **종합 현황 → 운영 지표**는 로그인 후 `GET /api/watch/dashboard/ops-metrics?day=YYYY-MM-DD`로 어제의 매무새 API 집계를 먼저 표시하고, 이어서 비교할 그 전날의 집계를 읽습니다. 자정부터 다음 자정 직전까지 한국 시간으로 집계하며, 로그인 실패는 관리자와 보안 담당자에게만 표시합니다. 운영 데이터 환경에서는 일일 보고서와 같은 통합 API 저장본을 우선합니다. 저장본이 없는 날이나 로컬 시범 데이터 환경에서는 통합 API에 직접 요청합니다. 이 조회로 데이터를 저장하거나 보고서를 생성하지 않습니다.
- **종합 현황의 자동 재조회**는 운영 지표와 사건·장애 요약에 적용합니다. 일시적인 연결 오류, 응답 시간 초과 또는 서비스 일시 중단이 발생하면 1초 후 실패한 항목만 한 번 더 조회합니다. 인증·권한·설정 오류, 호출 한도 초과, DB 오류, 응답 검증 실패는 자동 재시도하지 않습니다. 재조회도 실패하면 오류와 수동 조회 버튼을 표시합니다. 이전 날짜나 시연 자료로 대체하지 않습니다.
- **운영 지표**에서 최근 1시간과 24시간의 요청 수, 5xx 건수와 비율, 로그인 실패 건수를 확인합니다. 화면을 열어 두면 1분마다 갱신하고 백엔드 프로세스가 같은 조회를 공유합니다. 로그인 실패 건수는 로그인 요청의 401 응답 수입니다. 연속 실패 탐지 이벤트는 별도로 조회합니다.
- **로그**에서 기존 저장 기록과 통합 API 조회를 구분합니다. 인프라 담당자는 서비스 로그·트레이스·인프라 이벤트와 장애를, 보안 담당자는 보안 이벤트를 볼 수 있습니다. 관리자는 두 영역을 봅니다. 원문에 가까운 항목은 조회 기록 저장이 성공한 후 허용된 필드만 반환합니다.
- **운영 지표 → 일일 요약**에서 HTTP 지표는 서비스 DB에 저장한 값을 표시합니다. `GET /api/watch/ops/daily/{day}/metrics`가 HTTP 200과 `null`을 반환하면 선택한 날짜(`YYYY-MM-DD`)의 저장 행이 없다는 뜻입니다. 이 응답만으로 이벤트 건수나 워커 실행 여부를 판단할 수 없습니다.
- 보고서에서 여는 통합 API의 장애·경로별 트레이스는 조회 시점의 참고 자료입니다. 기존 보고서 본문과 승인 기록을 바꾸지 않습니다. [지표](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/contracts/metrics-summary.md)와 [로그·이벤트](https://github.com/saebyeok-baesong/SPEC-watch-nyang/blob/main/contracts/events-logs-read.md)의 시간은 화면에서 한국 시각으로 표시합니다.
- **OPS 장애 알림**은 `POST /api/ops/notifications`에서 서명을 검증한 뒤 `event_id`별로 한 번만 저장합니다. 알림 수신으로 일일 수집이나 초안 생성을 시작하지 않습니다.

### 전날 지표 저장과 일일 보고서 생성

웹 서버와 기본 로컬 Compose 구성은 워커를 시작하지 않습니다. 다음은 **운영 연동 시** 백엔드 컨테이너에서 외부 스케줄러가 매일 실행할 명령입니다. 시각은 모두 한국 시각(KST)입니다.

| 시각 | 백엔드 실행 명령 | 처리와 확인 방법 |
| --- | --- | --- |
| 00:10 | `python -m app.features.ops.daily --once` | [지표 워커](backend/app/features/ops/daily.py)가 전날 하루의 시간별 HTTP 요약을 `wn_log.daily_http_summary`에 한 번만 저장합니다. `saved` 또는 `existing`을 확인한 뒤 **운영 지표 → 일일 요약**에서 전날을 선택합니다. |
| 08:30 | `python -m app.features.watch_reports.daily_scheduler --once` | [보고서 워커](backend/app/features/watch_reports/daily_report.py)가 전날 지표와 이벤트를 확인하고 AI 초안의 인용을 검증합니다. `created` 또는 `existing`이면 **보고서 → 일일 종합**에서 기준일의 `RPT-D-YYYYMMDD`와 000판 근거를 확인합니다. |

상시 프로세스로 운영할 때는 각 명령의 `--once`를 `--watch`로 바꾸고 외부 예약 실행은 끕니다. `scheduled`는 실행 시각 전, `running`은 같은 회차의 작업이 진행 중이라는 뜻입니다. 두 경우 모두 종료 코드가 0일 수 있습니다.

**운영 연동 조건**

1. 시연 DB를 유지하고 운영 전용 서비스 DB에 `alembic upgrade head`로 [`0010_ops_daily_http`](backend/alembic/versions/0010_ops_daily_http.py)까지 적용합니다. 두 워커와 운영 조회 API의 `DATABASE_URL`은 이 DB를 가리켜야 합니다. `alembic current`와 `SELECT to_regclass('wn_log.daily_http_summary')`로 적용 버전과 테이블을 확인합니다.
2. 운영 워커에 `APP_ENV=production`, `WATCH_LOG_DATASET=production`, `OPS_API_BASE_URL`, `OPS_API_FULLSTACK_TOKEN`을 설정합니다. 지표 워커는 시범 데이터이거나 토큰이 없으면 실행을 거부합니다. 보고서 워커는 이 경우 기존 `wn_log`를 읽습니다. OPS 호출이 실패하면 시범 데이터로 전환하지 않습니다.
3. [보고서 워커](backend/app/features/watch_reports/daily_scheduler.py)는 운영 환경에서만 실행합니다. `JWT_SECRET_KEY`와 `AUDIT_HMAC_KEY`는 각각 예시와 다른 32자 이상의 값으로 설정합니다. 분석에 필요한 `LLM_PROVIDER=openai`와 `OPENAI_API_KEY`도 설정합니다. 비밀값은 배포 환경에서 주입합니다.

[이벤트 수집](backend/app/features/ops/collection.py) 대상은 전날 발생한 `maemusae-api`의 `environment=production` 이벤트 중 원본이 당일 08:30까지 수신한 기록입니다. 원본 수신 시각과 서비스 DB 적재 시각을 구분하며 기존 `event_id`는 덮어쓰지 않습니다. 예상한 기록이 없다면 원본의 환경 값과 수신 시각부터 확인하세요.

### 일일 보고서의 수집 결과 판정

**종합 현황 → 대상별 조회 결과**에서 전날의 운영 수집 상태를 확인합니다. `GET /api/watch/dashboard?collection_overview=true`의 `basis_date`는 설정된 데이터에서 마지막으로 집계를 완료한 날짜입니다. 화면의 운영 기준일은 이 값과 무관합니다. 수집 결과와 AI 분석 결과는 별도로 확인합니다.

| 수집 결과 | 종합 현황 | 일일 보고서 |
| --- | --- | --- |
| 마지막 페이지까지 조회하고 저장한 기록 수와 집계가 일치함 | 조회 완료 · `complete` | 0건인 영역은 `event_count` 집계 ID를 근거로 남깁니다. 두 영역 모두 0건이어도 000판을 만듭니다. 이벤트가 없다는 사실만으로 무장애나 안전을 단정하지 않습니다. |
| 최초 수집 시 HTTP 지표 누락, OPS 오류, 페이지 누락 또는 저장 실패 | 조회 실패 · `failed` | 해당 회차의 부분 저장을 취소하고 분석을 시작하지 않습니다. |
| 빈 영역의 수집 완료를 확인할 수 없거나 기록 수와 집계값이 다름 | 확인 필요 · `check` | 초안 생성을 보류합니다. 빈 기록을 정상 0건으로 처리하지 않습니다. |

분석은 저장한 입력으로 1분 간격을 두고 최초 시도를 포함해 최대 3회 진행합니다. 같은 날짜의 보고서가 있으면 다시 만들지 않습니다. 작성자는 000판의 별첨과 인용 근거를 확인하고 001판으로 저장한 뒤 결재를 요청합니다. 자동 승인·발송은 하지 않습니다.

## 알려진 임시 사항

- **운영 전환** — [인프라 이슈 #169](https://github.com/saebyeok-baesong/INFRA-watch-nyang/issues/169)에서 시연 계정·로그·보고서·결재·감사 이력을 보존하고, 별도 운영 DB와 조회 경로를 마련해 두 CronJob을 등록하도록 요청했습니다. 배포 후에는 두 작업의 실행 시각, 전날 지표 한 건, 원본과 대조한 이벤트 수, 보고서 번호와 근거를 확인합니다.
- **시연 환경** — 시연 웹에서 2026-12-24 일일 요약을 조회했을 때 ‘해당 날짜에 저장한 HTTP 지표가 없습니다’가 표시됐습니다. 시연 DB의 테이블 조회는 성공했고 해당 날짜의 저장 행은 없었습니다.
- **로컬 데이터** — 로컬 환경에서 `WATCH_LOG_DATASET`의 기본값은 `demo`입니다. 종합 현황에서는 통합 API 조회를 사용할 수 있고, 기존 시연 보고서는 보고서 메뉴에서 확인할 수 있습니다. 비교용 시안(`/watch/home2`)은 고정 예시 데이터를 사용합니다.
- **보고서 전달** — 권한이 있는 사용자는 서비스에서 최종 승인본을 열람하고 PDF로 내려받을 수 있습니다. 이메일이나 Discord로 보고서를 발송하는 기능은 아직 제공하지 않습니다.

## 변경 이력

- 2026-12-26 · v1.13 · 수정 · 종합 현황에서 기준일과 비교일의 집계를 순서대로 요청합니다. 통합 API 응답 시간 초과를 연결 오류와 구분하고 일시적인 조회 실패를 자동으로 재시도합니다.
- 2026-12-26 · v1.12 · 변경 · 종합 현황의 기준일을 한국 시간 전날로 통일하고 통합 API의 장애·보안 요약과 와치냥의 운영 기록을 구분합니다. 일일 요약과 트레이스의 응답 대기 시간을 하루 단위 지표와 동일하게 조정합니다.
- 2026-12-25 · v1.11 · 변경 · 종합 현황에서 전날 통합 API 운영 지표와 비교일을 보고서·사건 기준일과 구분해 표시합니다.
- 2026-12-25 · v1.10 · 변경 · 일일·긴급 보고서 PDF의 인용 근거를 항상 새 페이지에서 시작하도록 변경했습니다.
- 2026-12-25 · v1.9 · 변경 · 보고서 상세에 인용 근거 일괄 펼치기를 추가하고 PDF에 조회 가능한 상세 항목을 펼친 상태로 표시합니다.
- 2026-12-25 · v1.8 · 변경 · 최종 승인본을 최근 3건으로 줄이고 제목 아래에서 펼쳐 보는 검색 영역과 PDF 미리보기를 추가했습니다.
- 2026-12-25 · v1.7.1 · 보완 · 운영 지표와 화면 정렬, 두 워커의 실행 조건, 정상 0건과 수집 실패 판정, 시연·운영 환경별 확인 범위를 정리했습니다.
- 2026-12-25 · v1.7 · 변경 · 일일 보고서와 종합 현황에서 수집이 끝난 0건, 수집 실패, 완료 여부 미확인을 구분합니다.
- 2026-12-25 · v1.6 · 보완 · 이슈 #5의 통합 API 조회 권한과 00:10 지표 저장 및 08:30 보고서 처리 절차를 추가했습니다.
- 2026-12-24 · v1.5 · 보완 · 인프라 요청 #18에 따라 ARM64 이미지 빌드, ECR 게시 조건과 두 이미지의 digest 확인 절차를 추가했습니다.
- 2026-12-24 · v1.4 · 보완 · 현재 폴더 구조를 반영하고 실행 방식별 DB 준비, 관리자 로그인, 상태 확인과 테스트 절차를 정리했습니다.
- 2026-12-24 · v1.3 · 변경 · 두 보고서 목록에서 제목 링크를 유지하고 별도 상세 조회 링크를 작성자 열로 바꿨습니다.
- 2026-12-24 · v1.2 · 변경 · 세션을 복원할 수 없으면 로그인 페이지로 이동하고 인증 후 원래 요청한 화면으로 돌아가도록 변경했습니다.
