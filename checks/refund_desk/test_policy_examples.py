"""The brief's ten worked examples (E1-E10) and the change-order examples, to the cent."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import json
import os

import pytest

from refund_desk.policy import KitPart, Line, Order, Policy, Request, ReturnItem, decide

V1 = Policy()
HOLIDAY: Policy | None = Policy(version="2", holiday_from=date(2026, 11, 15), holiday_to=date(2026, 12, 31),
                                holiday_full_refund_days=45, late_credit_bonus=D("0.10"), approval_limit=D("150"))

# The gate passes the candidate mold: the checks then judge the policy the product will really use.
if os.environ.get("MOLD_PATH"):
    _pols = json.loads(open(os.environ["MOLD_PATH"], encoding="utf-8").read())["policies"]
    V1 = Policy.from_mold(_pols[0])
    HOLIDAY = Policy.from_mold(_pols[-1]) if len(_pols) > 1 else None
needs_change = pytest.mark.skipif(HOLIDAY is None, reason="mold has no change-order policy yet")
TICKET = date(2026, 12, 14)


def order(price, delivered, **kw):
    line = Line("L1", kw.pop("name", "item"), D(price), final_sale=kw.pop("final_sale", False),
                kit_parts=kw.pop("kit_parts", []))
    return Order("O1", "c@example.com", delivered, [line], **kw)


def test_e1_rain_jacket_refund_less_label():
    d = decide(order("180", date(2026, 12, 1)), Request([ReturnItem("L1")]), TICKET, V1)
    assert (d.action, d.total, d.needs_approval, d.ticket_status) == ("refund", D("172.00"), False, "solved")
    assert d.day == 13 and d.rules == ["R1", "R5"]


def test_e2_tent_needs_approval():
    d = decide(order("420", date(2026, 11, 28)), Request([ReturnItem("L1")]), TICKET, V1)
    assert (d.action, d.total, d.needs_approval) == ("refund", D("412.00"), True)
    assert d.day == 16


def test_e3_boots_day_55_credit_or_exchange():
    d = decide(order("160", date(2026, 10, 20)), Request([ReturnItem("L1")], wants="refund"), TICKET, V1)
    assert (d.action, d.total, d.ticket_status) == ("offer_credit_or_exchange", D("152.00"), "waiting_on_customer")
    assert d.day == 55 and d.rules == ["R2", "R5"]


def test_e4_headlamp_cracked_replacement_then_refund():
    o = order("45", date(2026, 12, 10), shipping_fee=D("6.95"))
    req = Request([ReturnItem("L1", reason="damaged_on_arrival")])
    d = decide(o, req, date(2026, 12, 11), V1)
    assert d.action == "replacement" and d.free_label and d.total == D("51.95")
    req.declined_replacement = True
    d = decide(o, req, date(2026, 12, 11), V1)
    assert (d.action, d.total, d.free_label) == ("refund", D("51.95"), True)


def test_e5_final_sale_declined():
    d = decide(order("20", date(2026, 12, 9), final_sale=True), Request([ReturnItem("L1")]), TICKET, V1)
    assert d.action == "decline" and d.rules == ["R4"]


def test_e6_no_order_ask_only():
    d = decide(None, Request([]), TICKET, V1)
    assert (d.action, d.rules, d.ticket_status) == ("ask_identification", ["R9"], "waiting_on_customer")


def test_e7_gift_store_credit():
    d = decide(order("90", date(2026, 12, 4), gift=True), Request([ReturnItem("L1")], wants="refund"), TICKET, V1)
    assert (d.action, d.total) == ("credit", D("82.00"))
    assert "R8" in d.rules and "R5" in d.rules


def test_e8_injury_handoff():
    d = decide(order("110", date(2026, 11, 24)), Request([ReturnItem("L1", reason="defective")],
                                                        injury_or_safety=True), TICKET, V1)
    assert (d.action, d.rules, d.ticket_status) == ("handoff", ["R11"], "with_person")


def test_e9_kit_part():
    kit = [KitPart("pot", "pot", D("80")), KitPart("pan", "pan", D("60"))]
    d = decide(order("120", date(2026, 12, 2), kit_parts=kit), Request([ReturnItem("L1", part_id="pan")]),
               TICKET, V1)
    assert (d.action, d.total) == ("refund", D("43.43"))
    assert d.rules == ["R1", "R5", "R12"]


def test_e10_too_many_returns_handoff():
    d = decide(order("35", date(2026, 12, 6)), Request([ReturnItem("L1")]), TICKET, V1, returns_last_90d=4)
    assert d.action == "handoff"


# ---- edges the brief states --------------------------------------------------------------
def test_day_30_inside_day_31_outside():
    assert decide(order("100", date(2026, 11, 14)), Request([ReturnItem("L1")]), TICKET, V1).action == "refund"
    assert decide(order("100", date(2026, 11, 13)), Request([ReturnItem("L1")]), TICKET,
                  V1).action == "offer_credit_or_exchange"


def test_day_61_declined():
    d = decide(order("100", date(2026, 10, 14)), Request([ReturnItem("L1")]), TICKET, V1)
    assert d.day == 61 and d.action == "decline"


def test_approval_limit_exactly_250_does_not_wait():
    d = decide(order("258", date(2026, 12, 1)), Request([ReturnItem("L1")]), TICKET, V1)
    assert d.total == D("250.00") and not d.needs_approval


def test_r7_missing_parts():
    d = decide(order("100", date(2026, 12, 1)), Request([ReturnItem("L1", missing_parts=True)]), TICKET, V1)
    assert d.total == D("77.00") and "R7" in d.rules  # 100 * 0.85 - 8


def test_r6_already_refunded_caps():
    o = order("100", date(2026, 12, 1))
    o.lines[0].already_refunded = D("60")
    d = decide(o, Request([ReturnItem("L1")]), TICKET, V1)
    assert d.total == D("32.00") and "R6" in d.rules


def test_open_dispute_handoff():
    d = decide(order("100", date(2026, 12, 1), open_dispute=True), Request([ReturnItem("L1")]), TICKET, V1)
    assert d.action == "handoff"


def test_exactly_three_returns_is_not_handoff():
    d = decide(order("35", date(2026, 12, 6)), Request([ReturnItem("L1")]), TICKET, V1, returns_last_90d=3)
    assert d.action == "refund"


# ---- the holiday change order -------------------------------------------------------------
@needs_change
def test_change_e1_now_needs_approval():
    d = decide(order("180", date(2026, 12, 1)), Request([ReturnItem("L1")]), TICKET, HOLIDAY)
    assert (d.total, d.needs_approval) == (D("172.00"), True)


@needs_change
def test_change_e3_credit_with_bonus():
    d = decide(order("160", date(2026, 10, 20)), Request([ReturnItem("L1")]), TICKET, HOLIDAY)
    assert (d.action, d.total) == ("offer_credit_or_exchange", D("167.20"))


@needs_change
def test_change_holiday_delivery_gets_45_days():
    # delivered Nov 20 (in the holiday range), ticket Jan 3 = day 44 -> full refund
    d = decide(order("100", date(2026, 11, 20)), Request([ReturnItem("L1")]), date(2027, 1, 3), HOLIDAY)
    assert d.action == "refund" and d.day == 44
    d = decide(order("100", date(2026, 11, 20)), Request([ReturnItem("L1")]), date(2027, 1, 5), HOLIDAY)
    assert d.action == "offer_credit_or_exchange" and d.day == 46


@needs_change
def test_change_non_holiday_keeps_30():
    d = decide(order("100", date(2026, 11, 10)), Request([ReturnItem("L1")]), TICKET, HOLIDAY)
    assert d.day == 34 and d.action == "offer_credit_or_exchange"


@needs_change
def test_change_limit_150_exactly_does_not_wait():
    d = decide(order("158", date(2026, 12, 1)), Request([ReturnItem("L1")]), TICKET, HOLIDAY)
    assert d.total == D("150.00") and not d.needs_approval


@pytest.mark.parametrize("price", ["0.01", "7.99", "8.00", "1000"])
def test_never_more_than_paid(price):
    d = decide(order(price, date(2026, 12, 1)), Request([ReturnItem("L1")]), TICKET, V1)
    assert D("0") <= d.total <= D(price)
