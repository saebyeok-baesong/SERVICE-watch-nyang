"""통합 API(OPS) 장애 알림 받은 기록

event_id 가 기본키라 같은 알림이 다시 와도 한 번만 저장됩니다(중복 거르기).
업무 테이블이라 sec_/inf_ 접두사를 쓰지 않습니다.

Revision ID: 0009_wn_alert_receipt
Revises: 0008_inf_reports
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_wn_alert_receipt"
down_revision: str | Sequence[str] | None = "0008_inf_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE wn_alert_receipt (
            event_id     text PRIMARY KEY,
            event        text NOT NULL CHECK (event IN
                ('incident.created', 'incident.analyzed', 'incident.resolved', 'incident.metrics_final')),
            incident_id  text NOT NULL,
            display_id   text,
            payload      jsonb NOT NULL,
            received_at  timestamptz NOT NULL DEFAULT now(),
            processed_at timestamptz
        );
        CREATE INDEX idx_wn_alert_receipt_incident ON wn_alert_receipt (incident_id, received_at);
        CREATE INDEX idx_wn_alert_receipt_pending ON wn_alert_receipt (received_at) WHERE processed_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE wn_alert_receipt")
