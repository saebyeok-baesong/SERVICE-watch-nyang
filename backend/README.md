# 와치냥 시범운영 이관과 종료

[인프라팀 배포·이관 절차서](docs/watchnyang-trial-runbook.md)에 파일 인계부터 운영 설정, 모의 이관, 개방 점검과 정식 전환까지 정리했다.

| 버전 | 날짜 | 구분 | 변경 내용 |
|---|---|---|---|
| 1.0 | 2026-12-24 | 변경 | 종전에는 개발 DB와 이름이 같으면 이관을 차단했다. 시범운영과 정식운영은 같은 서비스 DB를 쓰며, 원본과 대상 서버의 PostgreSQL 식별값을 대조한다. |
| 1.1 | 2026-12-24 | 추가 | 이관과 초기화 이력을 기존 감사로그에 남긴다. 시범운영 종료 전 삭제 대상과 확인값을 검토한다. |

## 시작 전

인프라 담당자가 서비스 쓰기, 일일 스케줄러와 외부 수집을 중지하고 대상 DB를 백업한다.
서비스 DB에 Alembic 마이그레이션을 적용하고 시범 계정 및 권한을 준비한다.
시범운영 중에는 API와 작업 프로세스에 `WATCH_LOG_DATASET=demo`를 명시한다.
이관·초기화 명령은 백엔드 디렉터리에서 별도로 실행한다. 앱 시작 시에는 실행되지 않는다.

승인된 대상 DB에 직접 접속해 아래 값 두 개를 확인하고 각각 `TARGET`, `TARGET_ID`로 지정한다.
원본과 대상에서 `pg_control_system()`을 조회할 수 있어야 한다. 확인이 안 되면 실행을 중단한다.
접속 문자열이나 키를 명령행, 저장소, 로그에 넣지 않는다.

```sql
SELECT current_database(), system_identifier::text || ':' || d.oid::text
FROM pg_catalog.pg_control_system(), pg_catalog.pg_database d
WHERE d.datname = current_database();
```

## 이관

1. 로컬 원본 담당자가 `python -m local_demo.transfer_demo export "$ARCHIVE"`로 새 파일을 만든다. 파일은 압축만 되므로 별도 암호화하여 안전하게 전달한다. 구버전 파일에는 원본 서버 식별값이 없어 다시 추출해야 한다.
2. 대상 담당자는 `DATABASE_URL`이 대상인지 확인한다. 처음에는 시범 업무 테이블 22개가 비어 있어야 한다. 계정·권한과 감사 이력, OPS 알림은 가져오지 않는다.
3. 아래 첫 명령은 같은 트랜잭션 안에서 두 번 검증한 뒤 롤백한다. 결과를 확인하고 승인받은 경우에만 두 번째 명령을 실행한다.

```sh
python -m local_demo.transfer_demo rehearse "$ARCHIVE" --target "$TARGET" --target-id "$TARGET_ID"
python -m local_demo.transfer_demo apply "$ARCHIVE" --target "$TARGET" --target-id "$TARGET_ID"
```

## 시범운영 종료

1. 서비스 쓰기, 수집과 스케줄러를 중지한다. 백업과 복구 가능 여부를 확인한다. 실제 운영 데이터를 먼저 넣지 않는다.
2. 첫 명령은 읽기 전용이다. 대상과 테이블별 건수를 검토하고 승인 후 출력된 확인값을 `CONFIRM`에 지정한다. 내용이 달라지면 다시 점검한다.

```sh
python -m local_demo.reset_trial --target "$TARGET" --target-id "$TARGET_ID"
python -m local_demo.reset_trial --target "$TARGET" --target-id "$TARGET_ID" --apply --confirm "$CONFIRM"
```

3. 초기화 대상은 이관 목록의 로그·사건·일일 집계·보고서·버전·근거·결재·분석 관련 22개 테이블 전체다. **시범 기간 중 추가·수정한 업무 데이터도 포함**된다. 계정·권한·감사로그·OPS 알림과 DB 구조는 유지한다. 시범용 계정의 비활성화는 관리자가 별도로 확인한다.
4. 전환 후에는 같은 DB에서 `WATCH_LOG_DATASET=production`으로 변경하고 정식 수집과 서비스 시작 여부를 확인한다. 시범 이관과 초기화는 다시 실행되지 않는다. 문제 발생 시 쓰기를 중지한 상태에서 백업 복구를 검토한다.
