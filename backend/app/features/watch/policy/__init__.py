"""공격 유형별 임계값·차단 정책 (보안 팀 표를 옮긴 데이터).

값은 attack_policy.json에만 있고 코드에는 숫자를 넣지 않습니다. 보안 팀이 값을 바꾸면 JSON만 고칩니다.
이 파일은 '정책이 무엇인가'를 읽는 용도이며, 실제 차단은 하지 않습니다.
"""

import json
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).with_name("attack_policy.json")


@lru_cache(maxsize=1)
def load_policy() -> dict:
    return json.loads(_PATH.read_text(encoding="utf-8"))


def get_rule(key: str) -> dict:
    for rule in load_policy()["rules"]:
        if rule["key"] == key:
            return rule
    raise KeyError(key)


def get_rule_by_rule_id(rule_id: str) -> dict | None:
    """로그의 rule_id(A-01 등)로 정책 찾기. 코드에 연결된 규칙만 있음"""
    return next((r for r in load_policy()["rules"] if r.get("rule_id") == rule_id), None)
