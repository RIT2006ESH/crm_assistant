from datetime import date

import pandas as pd
import pytest
from google.genai import errors

from src import ai_assistant, storage
from src.priority import score_lead
from src.rules import (
    find_duplicates,
    find_missing_followups,
    find_overdue,
    normalise_phone,
    suggest_followup,
)

TODAY = date(2026, 12, 4)

SAMPLE_CSV = """id,name,company,status,note,email,phone,last_contact,next_followup
L-101,Kabir Shah,BrightPath Consulting,Qualified,"Wants a demo by Monday, 7 Dec. The decision-maker will join.",,,2026-12-01,2026-12-02
L-102,Mira Joshi,EchoWorks,New,Needs a studio for 4 sessions next week. Asked about availability.,,,2026-12-04,
L-103,Riya Shah,Northstar Media,Contacted,Exploring options for next quarter. Asked for a portfolio.,,,2026-11-20,
L-104,Aarav Mehta,PixelNest Studio,New,Wants 20+ podcast episodes per month and asked for pricing.,aarav@pixelnest.in,+91 98765 43210,2026-12-03,2026-12-05
L-105,Aarav Mehta,PixelNest Studio,New,Submitted the form again.,aarav@pixelnest.in,+91 98765 43210,2026-12-04,
"""


class FakeAPIError(errors.APIError):
    def __init__(self, code: int):
        self.code = code


@pytest.fixture
def leads_file(tmp_path):
    path = tmp_path / "leads.csv"
    path.write_text(SAMPLE_CSV, encoding="utf-8")
    return path


@pytest.fixture
def leads(leads_file):
    return storage.load_leads(leads_file)


@pytest.fixture
def ai_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")


def row_of(leads: pd.DataFrame, lead_id: str) -> dict:
    return next(r for r in leads.to_dict("records") if r["id"] == lead_id)


def test_duplicate_pair_is_flagged_not_removed(leads):
    dups = find_duplicates(leads)
    assert len(dups) == 1
    assert dups[0]["ids"] == ["L-104", "L-105"]
    assert dups[0]["matched_on"] == ["email", "phone"]
    assert "email" in dups[0]["reason"] and "phone" in dups[0]["reason"]
    assert len(leads) == 5


def test_phone_matching_ignores_formatting():
    assert normalise_phone("+91 98765 43210") == normalise_phone("098765-43210")


def test_short_phone_numbers_are_not_matched():
    assert normalise_phone("12345") == ""


def test_overdue_followup_is_found(leads):
    overdue = find_overdue(leads, TODAY)
    assert [item["id"] for item in overdue] == ["L-101"]
    assert overdue[0]["days_overdue"] == 2


def test_missing_followups_get_suggested_dates(leads):
    missing = find_missing_followups(leads)
    assert [item["id"] for item in missing] == ["L-102", "L-103", "L-105"]
    assert suggest_followup("High", TODAY)[0] == date(2026, 12, 5)
    assert suggest_followup("Medium", TODAY)[0] == date(2026, 12, 7)
    assert suggest_followup("Low", TODAY)[0] == date(2026, 12, 11)


def test_suggestion_does_not_change_stored_data(leads, leads_file):
    suggest_followup("High", TODAY)
    reloaded = storage.load_leads(leads_file)
    assert pd.isna(row_of(reloaded, "L-102")["next_followup"])


def test_existing_followup_is_not_overwritten(leads, leads_file):
    assert "L-104" not in [item["id"] for item in find_missing_followups(leads)]
    storage.save_leads(leads, leads_file)
    reloaded = storage.load_leads(leads_file)
    assert row_of(reloaded, "L-104")["next_followup"] == date(2026, 12, 5)
    assert pd.isna(row_of(reloaded, "L-102")["next_followup"])


def test_future_low_urgency_lead_is_low(leads):
    ai_result = {"summary": "x", "intent": "Medium", "next_action": "y"}
    result = score_lead(row_of(leads, "L-103"), ai_result, TODAY)
    assert result["priority"] == "Low"
    assert "next quarter" in result["reason"].lower()


def test_overdue_demo_lead_is_high(leads):
    ai_result = {"summary": "x", "intent": "Medium", "next_action": "y"}
    result = score_lead(row_of(leads, "L-101"), ai_result, TODAY)
    assert result["priority"] == "High"
    assert "overdue" in result["reason"].lower()


def test_ai_rate_limit_returns_error_and_rules_still_work(leads, ai_env, monkeypatch):
    def raise_rate_limit(client, model, note):
        raise FakeAPIError(429)

    monkeypatch.setattr(ai_assistant, "request_analysis", raise_rate_limit)
    result = ai_assistant.analyse_note("Wants a demo next week.")

    assert result["kind"] == "rate_limit"
    assert "error" in result

    scored = score_lead(row_of(leads, "L-101"), result, TODAY)
    assert scored["source"] == "fallback"
    assert scored["priority"] == "High"
    assert len(find_duplicates(leads)) == 1
    assert len(find_overdue(leads, TODAY)) == 1


def test_missing_api_key_returns_clear_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = ai_assistant.analyse_note("Wants a demo.")
    assert result["kind"] == "missing_key"
    assert "GEMINI_API_KEY" in result["error"]


@pytest.mark.parametrize("reply", [
    "this is not json",
    '{"summary": "ok", "intent": "Urgent", "next_action": "call"}',
])
def test_bad_ai_reply_is_an_error(reply, ai_env, monkeypatch):
    monkeypatch.setattr(ai_assistant, "request_analysis", lambda client, model, note: reply)
    result = ai_assistant.analyse_note("Wants a demo.")
    assert result["kind"] == "bad_response"


def test_activity_log_is_written(tmp_path):
    log_file = tmp_path / "log.csv"
    storage.append_log("L-102", "approved", "Next follow-up set", path=log_file)
    storage.append_log("L-101", "ai error", "rate limit", path=log_file)
    log = storage.read_log(10, path=log_file)
    assert list(log.columns) == storage.LOG_COLUMNS
    assert list(log["action"]) == ["ai error", "approved"]