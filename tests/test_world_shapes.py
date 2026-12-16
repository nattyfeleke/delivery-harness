"""Shapes the real Sim Hours world answers with (run 01a27a42, 15 Dec 2026)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness import discovery
from harness.world import WorldError, _unwrap

FIXTURES = Path(__file__).resolve().parent.parent / "scripts" / "fixtures"


def test_unwraps_world_tool_answer():
    raw = {"ok": True, "data": {"persona_id": "rosa", "reply": "R11 Hand to a person."}, "error": None, "grade": None}
    assert _unwrap("ask_person", raw) == {"persona_id": "rosa", "reply": "R11 Hand to a person."}


def test_unwraps_service_answer_two_layers():
    raw = {"ok": True, "data": {"status": "ok", "replayed": False, "tool": "helpdesk_get_ticket",
                                "response": {"text": "Returning the socks", "ticket_id": "TK-131"}},
           "error": None, "grade": None}
    assert _unwrap("helpdesk_get_ticket", raw)["text"] == "Returning the socks"


def test_service_outage_is_a_transient_error():
    raw = {"ok": True, "data": {"status": "unavailable", "replayed": False, "tool": "helpdesk_get_ticket",
                                "response": {"error": "service_unavailable", "status": 503}},
           "error": None, "grade": None}
    with pytest.raises(WorldError) as err:
        _unwrap("helpdesk_get_ticket", raw)
    assert err.value.transient


def test_refused_call_is_a_permanent_error():
    raw = {"ok": False, "data": None, "error": {"code": "invalid_args", "message": "payments_label: check arguments"},
           "grade": None}
    with pytest.raises(WorldError) as err:
        _unwrap("payments_label", raw)
    assert not err.value.transient and "invalid_args" in str(err.value)


def test_people_come_from_personas_not_the_whole_view():
    view = json.loads((FIXTURES / "halden_view.json").read_text(encoding="utf-8"))
    brief = {"ok": True, "data": {"run": {"phase": {"id": "order", "title": "Order"}}, "components": [
        {"id": "live.helpdesk", "name": "Help desk", "role": "service"}], **view}, "error": None, "grade": None}
    people = discovery.people_from_brief(brief)
    assert [p["id"] for p in people] == ["rosa", "tomas", "ivy", "sam"]


def test_follow_ups_ask_for_rules_nobody_stated():
    said = ["R11 Hand to a person.", "R10 Approval.", "R5 Shipping.", "R6 Cap.", "R2 Late returns.", "R1 Return window.",
            "R9 Identification.", "R3 applies"]
    people = [{"id": "ivy", "role": "support-team-lead"}, {"id": "sam", "role": "it-engineer"}]
    asks = discovery.follow_up_rules(said, people)
    assert [q for _, q, _ in asks] == [f"What does rule R{n} of the returns policy say?" for n in (4, 7, 8, 12)]
    assert {p for p, _, _ in asks} == {"ivy"}


def test_every_question_fits_ask_person():
    view = json.loads((FIXTURES / "halden_view.json").read_text(encoding="utf-8"))
    plan = discovery.plan_questions(discovery.people_from_brief({"personas": view["personas"]}))
    assert plan and all(len(q) <= 500 for _, q, _ in plan)
    assert {p for p, _, _ in plan} == {"rosa", "tomas", "ivy", "sam"}
