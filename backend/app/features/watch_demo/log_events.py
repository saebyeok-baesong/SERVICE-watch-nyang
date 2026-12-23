"""Server-side dataset selection for wn_log reads."""

from typing import Literal

from app.core.config import settings

LogDataset = Literal["demo", "production"]


def log_dataset() -> LogDataset:
    return settings.watch_log_dataset or ("demo" if settings.app_env == "local" else "production")
