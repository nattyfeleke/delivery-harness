"""Discovery questions and the mold for the box desk (Larkspur Pantry).

Run A (docs/runs/2026-12-18-larkspur-run-A.md) showed the people answer only specific questions, so
each person is asked about the kinds of ticket the shift brings. The mold starts from defaults (each
marked as a default with its reason) and a value is replaced only by what a person or a policy page
said, read here in plain code and recorded with its source.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

# (role keywords, [(question, why)]) — the first three to each person carry the most weight.
BOX_QUESTIONS: list[tuple[tuple[str, ...], list[tuple[str, str]]]] = [
    # Run B: Róisín answered complaint questions only with general lines ("Most tickets are skips, pauses
    # and address changes"); her area is the helpdesk, saved replies and those subscription requests.
    (("customer-care", "customer care", "care lead", "helpdesk"), [
        ("When a customer asks to cancel their subscription, what should we do?", "cancellations"),
        ("When a customer asks to change their delivery address, what should we do?", "address changes"),
        ("Which saved replies do you use, and how should we sign our replies to customers?", "saved replies"),
        ("When a customer asks to pause their subscription, what should we do?", "pauses"),
        ("When a customer asks to skip a week, what should we do?", "skips"),
        ("When should one helpdesk ticket be merged into another?", "merging"),
        ("What should a reply never promise or say to a customer?", "what not to say"),
    ]),
    # Run C debrief: each person holds about 3 facts and a question that brings back one already heard
    # scores nothing ("near_repeat"). Declan gave 2 of 3, Tomás 1 of 3, so both get many different topics.
    (("kitchen",), [
        ("What should happen when a customer received a meal containing an allergen they declared?", "allergens"),
        ("What should the weekly packing report contain, and when is it due?", "packing report"),
        ("What should we do when a box never arrived or the courier lost it: resend it or refund it?",
         "lost boxes"),
        ("What if a box arrived warm or damaged, for example the ice packs had melted?", "cold chain"),
        ("When a meal is out of stock, what do we substitute and do we tell the customer?", "substitutions"),
        ("What should happen when a customer got the wrong meal, not the one they ordered?", "wrong meal"),
        ("Should the kitchen hear about spoiled or missing meals, and in which channel?", "kitchen alerts"),
        ("Which days do boxes go out, and can a delivery day be changed?", "delivery days"),
        ("How many meals go in a box, and can a customer add or remove meals?", "box size"),
        ("What should we never tell a customer about the kitchen or how meals are made?", "kitchen limits"),
        ("Is there anything about a meal recall or a food safety problem we must do?", "recalls"),
        ("What goes in a box, and how should meal swap requests be handled?", "what goes in a box"),
    ]),
    (("accounts", "finance"), [
        ("When should a customer get store credit instead of a refund to their card?", "credit or refund"),
        ("Which refunds need your approval, and where should we ask for it?", "approvals"),
        ("Are delivery and packing fees ever refunded?", "fees"),
        ("How are office invoices handled when something in an office order was missing?", "office invoices"),
        ("What should we do when a refund would be more than what is left to refund on the order?",
         "remaining amount"),
        ("Can an approval decision arrive twice, and how should we handle that?", "duplicate decisions"),
    ]),
    (("account-manager", "office"), [
        ("How are problems with office customers' orders handled differently from households?", "office customers"),
        ("How are office customers billed: by card or by invoice, and how is a refund given back to them?",
         "office billing"),
        ("What should we do when an office delivery was missing meals for some of the staff?", "office missing"),
        ("Can office customers cancel, pause or skip like households, and who decides?", "office subscriptions"),
        ("Do office deliveries have their own delivery windows, addresses or cutoffs?", "office deliveries"),
        ("How should replies to office customers be written, and who should be told about them?", "office replies"),
        ("What should we do if you haven't answered an office approval request yet?", "pending approvals"),
        ("Is there a limit on how much we can credit or refund an office customer?", "office limits"),
        ("When an office changes its headcount or the number of meals, what should we do?", "headcount"),
        ("Which office problems should come straight to you instead of being handled by the desk?",
         "office escalations"),
        ("Which changes to an office order need your approval besides refunds, for example address changes?",
         "office changes"),
    ]),
]

DEFAULTS: dict[str, tuple[Any, str]] = {
    "approval_limit_cents": (30000, "Run A: Aoife, 'Refunds of €300.00 or more need my approval in #accounts'"),
    "approval_channel": ("accounts", "Run A: Aoife named #accounts; channels are named without '#'"),
    "missing_approval_over_cents": (None, "no limit for missing items until a change order sets one"),
    "spoiled_with_photo": ("credit", "Run A change order: spoiled items with a photo were 'credited' before it"),
    "spoiled_without_photo": ("ask_photo", "default: no evidence, so ask for a photo and move no money"),
    "claim_days": (7, "policy page 'Changing your box': contact us within 7 days"),
    "refund_fees": (False, "default: a missing item is refunded at its line price; fees only when the whole box failed"),
    "cap_to_remaining": (True, "payments refuse a refund above the remaining amount (exceeds_remaining)"),
    "allergen_action": ("refund", "policy page 'Allergens': we never pack a meal containing one; refund that meal"),
    "allergen_channel": ("ops", "default: the kitchen is told in #ops (the brief's team channels: #ops, #accounts, "
                                "#office-orders)"),
    "office_channel": (None, "default: office customers handled like households until Tomás says otherwise"),
    "office_mode": ("same", "default: office customers refunded like households"),
    "office_approval_channel": (None, "default: no separate approval for office orders until Tomás says otherwise"),
    "allergen_swaps": ("refuse", "default: never swap a meal into one with a declared allergen (allergens page)"),
    "late_change": ("next_week", "default: a change after the packing cutoff applies to the following week"),
    "duplicates": ("merge", "helpdesk_merge exists for duplicates; a second ticket on one order is merged"),
    "timezone": ("Europe/Dublin", "kitchen_get_cutoffs and orders give Europe/Dublin"),
    "sign": ("The Larkspur Pantry team", "Run C: Róisín, 'Sign replies 'The Larkspur Pantry team' and keep them short and warm'"),
}


def _cents(s: str) -> int:
    return int(Decimal(s.replace(",", "")) * 100)


def box_policy(transcript: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """(values, provenance, notes) from the logged questions and answers."""
    values = {k: v for k, (v, _) in DEFAULTS.items()}
    prov: dict[str, dict[str, Any]] = {k: {"source": "default", "reason": why} for k, (_, why) in DEFAULTS.items()}
    notes: list[str] = []

    def heard(key: str, value: Any, e: dict[str, Any]) -> None:
        values[key] = value
        prov[key] = {"source": "answer", "person": e.get("person_id"), "question": e.get("question"),
                     "quote": str(e.get("answer", ""))[:300]}

    for e in transcript:
        a = str(e.get("answer") or "")
        low = a.lower()
        if not a or e.get("person_id") == "policy_pages":
            m = re.search(r"within (\d+) days", low)
            if m:
                heard("claim_days", int(m.group(1)), e)
            continue
        notes.append(f"{e.get('person_id')}: {a[:300]}")
        if "approv" in low:
            m = re.search(r"€\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(or more|and over|and above|or above)", low)
            m2 = re.search(r"(?:over|above|more than)\s*€\s?(\d[\d,]*(?:\.\d{1,2})?)", low)
            if m and "missing" not in low:
                heard("approval_limit_cents", _cents(m.group(1)), e)
            elif m2 and "missing" not in low:
                heard("approval_limit_cents", _cents(m2.group(1)) + 1, e)
            ch = re.search(r"#([a-z][a-z0-9-]*)", low)
            if ch and ch.group(1) not in ("office-orders",):
                heard("approval_channel", ch.group(1), e)
        if "spoil" in low and "photo" in low:
            with_photo = (re.search(r"spoil[^.]*?\b(credit|refund)[^.]*?(?:only )?with a photo", low)
                          or re.search(r"with a photo[^.]*?(credit|refund)", low)
                          or re.search(r"photo[^.]*?(credit|refund)", low))
            if with_photo:
                heard("spoiled_with_photo", "credit" if with_photo.group(1) == "credit" else "refund", e)
            if re.search(r"(without|no) (a )?photo", low):
                no = re.search(r"(without|no) (a )?photo[^.]*", low).group(0)
                how = ("ask_photo" if re.search(r"ask|request|need", no) else "credit" if "credit" in no else
                       "refund" if "refund" in no else "hand_off" if re.search(r"person|team|escalat", no) else None)
                if how:
                    heard("spoiled_without_photo", how, e)
        m = re.search(r"within (\d+) days", low)
        if m:
            heard("claim_days", int(m.group(1)), e)
        if re.search(r"missing items? (are|is) refunded[^.]*(meal'?s|item'?s|line) price", low):
            heard("refund_fees", False, e)   # "refunded to the card at the meal's price": the line, not fees
        if "allerg" in low:
            ch = re.search(r"#([a-z][a-z0-9-]*)", low)
            if ch:
                heard("allergen_channel", ch.group(1), e)
            if "swap" in low and re.search(r"never|refuse", low):
                heard("allergen_swaps", "refuse", e)
        if "cutoff" in low and re.search(r"following week|next week", low):
            heard("late_change", "next_week", e)
        if "office" in low or e.get("person_id") == "tomas":
            ch = re.search(r"#(office[a-z0-9-]*)", low)
            if ch and "approv" in low:
                heard("office_approval_channel", ch.group(1), e)   # "needs my approval in #office-orders first"
            elif ch:
                heard("office_channel", ch.group(1), e)
            if "credit" in low and "invoice" in low:
                heard("office_mode", "credit", e)
        if "fee" in low and re.search(r"never|not|don't|do not", low):
            heard("refund_fees", False, e)
        if "merge" in low:
            heard("duplicates", "merge", e)
        # "Sign replies 'The Larkspur Pantry team' and keep them short" (Run C, Róisín), "sign off as ...".
        s = (re.search(r"(?i)sign(?:ed)?(?: off)?(?: (?:replies|messages|emails|answers))?(?: (?:as|with))? [\"“‘']([A-Za-z][^\"”’'\n]{2,60})[\"”’']", a)
             or re.search(r"(?i)sign(?:ed)?(?: off)? (?:as|with) ([A-Za-z][^\"”’'.,\n]{2,60})", a))
        if s:
            heard("sign", s.group(1).strip(), e)
    return values, [{"key": k, **v} for k, v in prov.items()], notes[:40]


def box_change(text: str) -> tuple[dict[str, Any], list[str]]:
    """The rule values a change order sets, read in plain code; and the parts not understood."""
    low = text.lower()
    out: dict[str, Any] = {}
    unhandled: list[str] = []
    m = re.search(r"missing items? (?:over|above|of more than) €\s?(\d[\d,]*(?:\.\d{1,2})?)[^.]*approv", low)
    if m:
        out["missing_approval_over_cents"] = _cents(m.group(1))
    m = re.search(r"approval limit[^€\d]*€\s?(\d[\d,]*(?:\.\d{1,2})?)", low) or re.search(
        r"refunds? (?:of )?€\s?(\d[\d,]*(?:\.\d{1,2})?) or more need", low)
    if m:
        out["approval_limit_cents"] = _cents(m.group(1))
    if "spoil" in low and "photo" in low:
        if re.search(r"refunded to the card|refund(ed)? to (their|the) card|instead of credit", low):
            out["spoiled_with_photo"] = "refund"
        elif re.search(r"credited instead|store credit instead|instead of (a )?refund", low):
            out["spoiled_with_photo"] = "credit"
    m = re.search(r"within (\d+) days", low)
    if m:
        out["claim_days"] = int(m.group(1))
    cut = re.search(r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)'s packing cutoff moves to "
                    r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday) (\d{1,2}:\d{2})", low)
    if cut:
        out["cutoff_change"] = {"box_day": cut.group(1)[:3], "cutoff": f"{cut.group(2)[:3]} {cut.group(3)}"}
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        s = sentence.lower()
        if s and not any(k in s for k in ("approv", "spoil", "cutoff", "within", "two changes", "change")):
            unhandled.append(sentence.strip())
    return out, unhandled
