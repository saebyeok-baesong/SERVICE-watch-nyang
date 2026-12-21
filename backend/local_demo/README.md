# 로컬 가상 데이터

`manage.py`는 인프라·보안 제공처를 흉내 내는 별도 로컬 DB `watchnyang_source_local`과 가상 로그를 만듭니다. `seed_reports.py`는 그 DB의 사건과 집계를 읽어 `watchnyang_service` 업무 DB에 가상 보고서를 만듭니다. 두 스크립트는 연결 설정이 로컬 `watchnyang_service`, 포트 55432, `APP_ENV=local`이 아닌 경우 실행을 거부합니다. 실제 보안 RDS에는 접속하지 않습니다.

```bash
cd backend
.venv/bin/python -m local_demo.manage --seed
.venv/bin/python -m local_demo.seed_reports
```

실제 홈의 기준일은 최근 조회를 완료한 날의 데이터 날짜입니다. 로컬 일일보고서 작업은 매일 오전 08:30(KST)에 전일 발생 로그 중 08:30까지 수신된 건을 집계합니다. 샘플의 출처와 내용이 시드 정의와 일치하면 `backend/.env`에 설정된 OpenAI 모델로 분석하고, 000판과 인용 근거를 함께 저장합니다.

`--watch` 실행 중 분석에 실패하면 저장된 같은 입력으로 1분 뒤 재시도합니다. 최초 실행을 포함해 자동 분석은 최대 3회입니다. 이후에는 아래의 `--retry` 명령으로 같은 입력을 수동 재시도할 수 있습니다. 해당 날짜의 보고서가 이미 있으면 건너뜁니다. 검증할 합성 로그가 없는 날에는 보고서를 만들지 않습니다.

```bash
# 로컬에서 한 번 실행
.venv/bin/python -m local_demo.daily_report
# 작업을 실행한 상태에서 매일 08:30 KST에 반복
.venv/bin/python -m local_demo.daily_report --watch
# 검증용 전일 로그는 필요할 때만 별도로 준비
.venv/bin/python -m local_demo.seed_daily_report_day --day 2026-12-21
```

실제 AI 검증은 필요할 때만 아래 명령으로 실행합니다. 등록된 합성 로그를 시드 정의와 대조한 뒤 분석 입력을 로컬 DB에 보관합니다. 긴급 최종보는 복구가 확인된 샘플 장애를 대상으로 합니다. OpenAI는 `backend/.env`에 저장된 모델명과 키를 읽고 모델의 기본 샘플링 설정을 사용합니다.

```bash
# backend 디렉터리에서 실행합니다.
.venv/bin/python -m local_demo.seed_daily_report_day --day 2026-12-18
.venv/bin/python -m local_demo.ai_report RPT-D-20261218 --provider openai
.venv/bin/python -m local_demo.ai_report RPT-I-INC-20261218-904 --provider openai
# 분석에 실패한 보고서만 저장된 동일 입력으로 재시도합니다.
.venv/bin/python -m local_demo.ai_report RPT-D-20261218 --retry
```

분석이 성공하면 보고서 000판과 본문에 인용한 로그가 함께 저장됩니다. 실패 이력과 재시도 이력은 `wn_report_demo.ai_report_attempt`에서 볼 수 있습니다. 같은 보고서 번호가 이미 있으면 건너뜁니다. Apple Foundation Models를 사용할 수 있는 Mac에서는 새 보고서를 생성할 때 `--provider apple`도 선택할 수 있습니다.

가상 일일 보고서 1건과 보안·인프라 긴급 보고서 각 1건을 넣습니다. 보고서 내용은 AI 호출 없이 만든 가상 수동 예시입니다. 초안과 작성 완료만 기록하며 승인·발송 사실을 만들지 않습니다. 보고서 번호가 이미 있으면 내용과 이력을 덮어쓰지 않고 건너뜁니다. 화면에서 이 시스템 작성 가상 보고서는 실제 관리자(MASTER) 계정이 로그인해야 조회할 수 있습니다. 역할 미리보기는 실제 권한이 아닙니다.

기존 로컬 보안·인프라 테스트 계정으로 실제 홈의 **내가 할 일**을 확인하려면 `.venv/bin/python -m local_demo.seed_report_tasks`를 실행합니다. 인프라 담당에게 긴급 보고서 1차 승인, 보안 담당에게 반려된 일일 보고서 수정을 배정하는 가상 보고서 두 건을 추가합니다. 기존 보고서 번호와 계정은 보존합니다.

사용자가 화면 연결에 재사용하는 가상 데이터를 보존해 달라고 요청했습니다. 기존 DB나 데이터를 삭제·초기화하지 마세요. `--seed`를 다시 실행해도 기존 고정 ID 행은 바꾸지 않습니다. 이미 저장된 집계는 나중에 로그가 변경되어도 자동으로 다시 계산되지 않습니다.

홈3의 보고서 상태와 로컬 상세 화면(`/watch/reports/local/{보고서번호}`)은 로그인한 사용자의 권한 범위에서 로컬 보고서 본문과 근거를 조회합니다. 기존 정적 보고서 화면은 별도 예시이며 승인·반려·발송은 아직 DB에 연결되지 않았습니다. 이 코드는 운영 데이터 수집이나 최종 권한 관리 구현이 아닙니다.

로그인 없이 화면을 확인할 때는 조회 전용 서버를 사용합니다. 이미 만들어 둔 가상 보고서와 보안 이벤트 실습용 로그를 읽습니다.

```bash
# 첫 번째 터미널 (저장소 루트에서)
cd backend
.venv/bin/python -m local_demo.preview
```

```bash
# 두 번째 터미널 (저장소 루트에서)
cd frontend
NEXT_PUBLIC_WATCH_LOCAL_READ_ONLY=1 API_PROXY_TARGET=http://127.0.0.1:8002 NEXT_DIST_DIR=.next-home3-preview npm run dev -- --hostname 127.0.0.1 --port 3000
```

`http://localhost:3000/watch/home1-1`을 열면 보고서 진행 상태와 상세 화면을 확인할 수 있습니다. `/watch/home3`과 `/watch/logs`도 같은 주소에서 열립니다. 기존 개발 서버에서 계정 권한과 로그인 흐름을 시험할 수 있습니다.
