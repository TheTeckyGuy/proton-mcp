"""The category tools against a stand-in for the internal proton-cli service. Synthetic data."""
import pytest

import categories
from conftest import S

TID = "A" * 86 + "=="
THREAD = {"id": TID, "subject": "Sale", "senders": [{"name": None, "address": "news@shop.example"}],
          "last_message": "2026-12-25T10:00:00-05:00", "messages": 1, "unread": True, "categories": ["primary"], "expires": None}


def test_list_categories(service, call):
    service.answer = 200, {"categories": [{"name": "primary", "shown": True}, {"name": "updates", "shown": False}]}
    assert call("list_categories")["categories"][1] == {"name": "updates", "shown": False}
    service.answer = 200, {"categories": [{"name": "primary", "shown": None}]}
    assert call("list_categories")["categories"] == [{"name": "primary", "shown": None}]
    assert service.asked == [("GET", "/categories", None)] * 2


def test_list_inbox_threads_sends_only_what_was_given(service, call):
    service.answer = 200, {"threads": [THREAD], "total": 1, "page": 0, "has_more": False}
    out = call("list_inbox_threads", category="primary", newer_than="3h")
    assert out["threads"] == [THREAD]
    assert service.asked == [("POST", "/threads", {"category": "primary", "newer_than": "3h", "unread_only": False,
                                                   "limit": 50, "page": 0})]


def test_move_reports_the_previous_category(service, call):
    row = {"id": TID, "subject": "Sale", "previous": ["primary"]}
    service.answer = 200, {"category": "promotions", "moved": [row], "already_there": [], "refused_by_proton": []}
    assert call("move_to_category", thread_ids=[TID], category="promotions")["moved"] == [row]
    assert service.asked == [("POST", "/move", {"thread_ids": [TID], "category": "promotions"})]


def test_only_a_category_can_be_named(service, call):
    for category in ("trash", "archive", "Primary", ""):
        with pytest.raises(ValueError):
            call("move_to_category", thread_ids=[TID], category=category)
    assert service.asked == []


@pytest.mark.parametrize("answer, expected", [
    ((400, {"error": "list the inbox threads again"}), "list the inbox threads again"),
    ((503, {"error": "proton-mail-cli is not signed in"}), "not signed in"),
    ((500, b"<html>"), r"error \(500\)"),
    ((200, b"not json"), "can't be read"),
])
def test_errors_reach_the_user(service, call, answer, expected):
    service.answer = answer
    with pytest.raises(ValueError, match=expected):
        call("move_to_category", thread_ids=[TID], category="social")


def test_mail_works_without_the_service(store, call):
    with pytest.raises(ValueError, match="other mail tools"):  # nothing listens on the address in conftest
        call("list_categories")
    assert call("list_folders", account="test")["folders"]


def test_the_service_is_never_asked_through_a_proxy(service, call, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    service.answer = 200, {"categories": []}
    assert call("list_categories") == {"categories": []}


def test_instructions_match_the_switches():
    assert "move threads" in S.server.instructions and "move threads" not in categories.instructions(False)
