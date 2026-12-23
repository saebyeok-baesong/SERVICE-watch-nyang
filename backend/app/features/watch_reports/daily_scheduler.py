"""Opt-in daily worker for the service DB. The web process never starts a timer."""

import argparse

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.core.config import EXAMPLE_AUDIT_HMAC_KEY, settings
from app.features.watch_reports.daily_report import run_scheduler
from app.llm.config import llm_settings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the WatchNyang service DB report job at 08:30 KST")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="Run the due job and exit (external schedule)")
    mode.add_argument("--watch", action="store_true", help="Wait for each KST cutoff in this worker")
    args = parser.parse_args(argv)
    if settings.app_env != "production":
        parser.error("운영 작업은 APP_ENV=production에서만 실행합니다.")
    if len(settings.audit_hmac_key) < 32 or settings.audit_hmac_key == EXAMPLE_AUDIT_HMAC_KEY:
        parser.error("운영 감사 기록에 필요한 AUDIT_HMAC_KEY 설정을 확인하세요.")
    if llm_settings.llm_provider != "openai":
        parser.error("운영 일일보고서는 LLM_PROVIDER=openai 설정이 필요합니다.")
    if not llm_settings.openai_api_key.strip():
        parser.error("일일보고서 분석에 사용할 OPENAI_API_KEY 설정을 확인하세요.")

    # This dedicated process records audit entries in the service DB only.
    engine = create_engine(
        settings.database_url, poolclass=NullPool, hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    # The worker owns retries. Each provider request must have its own persisted attempt.
    previous = llm_settings.llm_max_retries, llm_settings.llm_output_retries
    try:
        llm_settings.llm_max_retries = llm_settings.llm_output_retries = 0
        return run_scheduler(engine, watch=args.watch)
    finally:
        llm_settings.llm_max_retries, llm_settings.llm_output_retries = previous
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
