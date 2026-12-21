"""WatchNyang v3 기본 룰셋(14종) 로더.

임계값·등급·승격 기준은 `policy/default_ruleset.json`에서만 관리합니다.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_RULESET_PATH = Path(__file__).parent / "policy" / "default_ruleset.json"


@lru_cache(maxsize=1)
def load_default_ruleset() -> dict[str, Any]:
    """기본 룰셋 JSON 전체를 읽어 반환합니다."""
    return json.loads(_RULESET_PATH.read_text(encoding="utf-8"))


def list_default_rules() -> list[dict[str, Any]]:
    """기본 룰셋 14종 목록을 반환합니다."""
    return list(load_default_ruleset()["rules"])


def get_default_rule(rule_id: str) -> dict[str, Any]:
    """rule_id(예: AUTH-01)로 기본 룰 정의를 찾습니다."""
    for rule in load_default_ruleset()["rules"]:
        if rule["rule_id"] == rule_id:
            return rule
    raise KeyError(f"Unknown default rule_id: {rule_id}")


def default_notify_severities() -> frozenset[str]:
    """기본 Webhook 알림 발송 대상 등급(기본: P1, P2)을 반환합니다."""
    return frozenset(load_default_ruleset().get("notify_severities", ["P1", "P2"]))
