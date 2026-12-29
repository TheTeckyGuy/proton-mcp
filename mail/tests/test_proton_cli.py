"""Expirations, mailing lists and rules against a stand-in for the internal proton-cli service. Synthetic data."""
import pytest

import proton_cli

TID = "A" * 86 + "=="
THREAD = {"id": TID, "subject": "Sale", "previous": None}
SHOP = {"id": "l1", "name": "Shop", "sender": "news@shop.example", "received_30_days": 4, "received": 9, "unread": 3,
        "last_received": None, "unsubscribe": "one-click"}
RULE = {"id": "r1", "name": "Shop", "enabled": True}
SCRIPT = {**RULE, "script": "keep;", "cut": False}


@pytest.mark.parametrize("tool, args, path, body, answer", [
    ("set_expiration", {"thread_ids": [TID], "after_days": 30}, "/expire", {"thread_ids": [TID], "after_days": 30},
     {"expires": "2027-01-27T10:00:00-05:00", "changed": [THREAD], "not_changed": []}),
    ("set_expiration", {"thread_ids": [TID], "after_days": None}, "/expire", {"thread_ids": [TID], "after_days": None},
     {"expires": None, "changed": [], "not_changed": [THREAD]}),
    ("list_mailing_lists", {}, "/lists", {"limit": 50}, {"lists": [SHOP], "total": 1}),
    ("unsubscribe_list", {"list_id": "l1"}, "/unsubscribe", {"list_id": "l1"}, {"unsubscribed": SHOP}),
    ("list_rules", {}, "/rules", None, {"rules": [RULE]}),
    ("get_rule", {"rule_id": "r1"}, "/rule", {"rule_id": "r1"}, SCRIPT),
    ("create_rule", {"name": "Shop", "senders": ["@shop.example"], "expire_after_days": 30}, "/rules/create",
     {"name": "Shop", "senders": ["@shop.example"], "mark_read": False, "star": False, "expire_after_days": 30}, SCRIPT),
    ("switch_rule", {"rule_id": "r1", "enabled": False}, "/rules/switch", {"rule_id": "r1", "enabled": False},
     {**RULE, "enabled": False, "previous": True}),
])
def test_each_tool_passes_its_request_on(service, call, tool, args, path, body, answer):
    service.answer = 200, answer
    assert call(tool, **args) == answer
    assert service.asked == [("GET" if body is None else "POST", path, body)]


def test_after_days_is_never_guessed(service, call):
    with pytest.raises(ValueError, match="after_days"):
        call("set_expiration", thread_ids=[TID])
    assert service.asked == []


def test_a_refusal_reaches_the_user(service, call):
    service.answer = 400, {"error": "Shop wants a web page opened"}
    with pytest.raises(ValueError, match="web page"):
        call("unsubscribe_list", list_id="l1")


def test_a_change_with_no_answer_says_to_check(call):  # nothing listens on the address in conftest
    with pytest.raises(ValueError, match="list again"):
        call("switch_rule", rule_id="r1", enabled=False)
    with pytest.raises(ValueError) as error:
        call("list_rules")
    assert "may have been made" not in str(error.value)


def test_instructions_match_the_switches():
    assert "expiration" in proton_cli.instructions(True, False, False)
    assert proton_cli.instructions(False, False, False) == "You can read the user's mailing lists and mail rules. "
