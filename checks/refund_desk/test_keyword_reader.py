"""The keyword reader decides alone when no model answers (Gemini 503s in run 01a27a42), so it
must read the brief's examples right however the customer phrases them."""

from __future__ import annotations

from decimal import Decimal

import pytest

from refund_desk.policy import KitPart, Line
from refund_desk.reader import keyword_reading

ONE = [Line(line_id="L1", name="Hiking boots", price_paid=Decimal("160"), final_sale=False,
            already_refunded=Decimal("0"), kit_parts=[])]
KIT = [Line(line_id="L1", name="Cook kit", price_paid=Decimal("120"), final_sale=False,
            already_refunded=Decimal("0"),
            kit_parts=[KitPart(part_id="pot", name="", list_price=Decimal("80")),
                       KitPart(part_id="pan", name="", list_price=Decimal("60"))])]


@pytest.mark.parametrize("text", [
    "Hiking boots from HO-103, unworn, I want a refund.",
    "The boots from HO-103 were never worn, still in the box. Refund please.",
    "I haven't worn them at all. Order HO-103.",
    "Not used, tags still on.",
])
def test_unworn_is_unused(text):
    item = keyword_reading(text, ONE).request.items[0]
    assert item.unused and item.reason == "changed_mind"


@pytest.mark.parametrize("text", ["I wore them on two hikes and changed my mind.", "Used them a few times."])
def test_worn_is_used(text):
    assert not keyword_reading(text, ONE).request.items[0].unused


@pytest.mark.parametrize("text, reason", [
    ("Order HO-104 - the headlamp arrived cracked.", "damaged_on_arrival"),
    ("The headlamp came cracked in the box.", "damaged_on_arrival"),
    ("When I opened it the lens was broken.", "damaged_on_arrival"),
    ("The stove stopped working after a week.", "defective"),
    ("My lantern won't turn on anymore.", "defective"),
    ("The zipper broke on the second trip.", "defective"),
    ("You sent me the wrong size.", "wrong_item"),
    ("Too big, tags on, money back please.", "changed_mind"),
])
def test_reasons(text, reason):
    assert keyword_reading(text, ONE).request.items[0].reason == reason


@pytest.mark.parametrize("text", ["Returning just the pan from the cook kit, unused.", "Only sending back the pan."])
def test_one_kit_part_by_part_id_when_parts_have_no_name(text):
    item = keyword_reading(text, KIT).request.items[0]
    assert item.part_id == "pan"


def test_whole_kit_when_no_part_named():
    assert keyword_reading("Returning the cook kit, unused.", KIT).request.items[0].part_id is None


def _kit_named():
    return [Line(line_id="L1", name="Cook kit", price_paid=Decimal("120"), final_sale=False,
                 already_refunded=Decimal("0"),
                 kit_parts=[KitPart(part_id="pot", name="Pot", list_price=Decimal("80")),
                            KitPart(part_id="pan", name="Pan", list_price=Decimal("60"))])]


@pytest.mark.parametrize("text", [
    "I'm sending back the pan from the cook kit (HO-109), never used. Keeping the pot.",
    "Returning the pan only, I'm keeping the pot.",
    "I'll hang on to the pot but the pan is going back, unused.",
])
def test_a_kept_kit_part_is_not_the_one_returned(text):
    assert keyword_reading(text, _kit_named()).request.items[0].part_id == "pan"


def test_a_kit_returned_without_a_part_is_the_whole_kit():
    item = keyword_reading("Returning the cook kit without the pot, unused.", _kit_named()).request.items[0]
    assert item.part_id is None
