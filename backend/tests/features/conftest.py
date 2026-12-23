"""Production settings for the isolated, transactional test database."""

from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import get_db
from app.llm.config import llm_settings
from app.main import create_app


@pytest.fixture
def production(db, monkeypatch):
    for key, value in {
        "app_env": "production",
        "watch_log_dataset": None,
        "cookie_secure": True,
        "jwt_secret_key": token_urlsafe(48),
        "audit_hmac_key": token_urlsafe(48),
        "frontend_base_url": "https://reporting.example.invalid",
        "cors_origins": "https://reporting.example.invalid",
        "mail_backend": "smtp",
    }.items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(llm_settings, "llm_provider", "openai")
    monkeypatch.setattr(llm_settings, "openai_api_key", "")
    service = create_app()
    service.dependency_overrides[get_db] = lambda: db
    with TestClient(service) as client:
        yield client
