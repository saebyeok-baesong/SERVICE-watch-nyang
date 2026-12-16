from app.features.watch.policy import get_rule, get_rule_by_rule_id, load_policy


def test_policy_has_all_28_rules_in_six_groups():
    p = load_policy()
    assert len(p["rules"]) == 28
    assert set(p["groups"]) == set("ABCDEF")
    assert len({r["key"] for r in p["rules"]}) == 28  # 키는 겹치지 않는다
    for r in p["rules"]:
        assert r["group"] in p["groups"]
        assert r["source_status"] in {"none", "partial", "unverified"}


def test_password_brute_force_matches_code_rule_a01():
    r = get_rule("password_brute_force")
    assert get_rule_by_rule_id("A-01") == r
    assert r["parsed"]["threshold"] == {"count": 5, "window_seconds": 300}
    assert r["parsed"]["first_action"]["duration_seconds"] == 300
    assert r["parsed"]["on_repeat"]["count"] == 10
