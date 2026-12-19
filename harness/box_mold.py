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
    # How the people answer (Run C and E debriefs): each holds a few facts, each picked by the words of
    # the question; an answer already heard scores nothing ("near_repeat"). Run E: every question to
    # Tomás said "office" and got the same office rule 11 times, so his other questions avoid that word.
    (("customer-care", "customer care", "care lead", "helpdesk"), [
        ("When a customer asks to cancel their subscription, what should we do?", "cancellations"),
        ("When a customer asks to change their delivery address, what should we do?", "address changes"),
        ("Which saved replies do you use, and how should we sign our replies to customers?", "saved replies"),
        ("When a customer writes twice about the same problem, what do we do with the second ticket?",
         "duplicates"),
        ("After we reply, should a ticket be marked solved, pending or left open?", "ticket status"),
        ("How quickly must a customer get an answer, and what if we can't fix it today?", "response time"),
        ("What do we do when a customer is angry or threatens to leave?", "upset customers"),
        ("Can we offer a goodwill gesture or compensation beyond the refund?", "goodwill"),
        ("When should a ticket be handed to a person on the team instead of answered by the desk?", "hand-offs"),
        ("What should a reply never promise or say to a customer?", "what not to say"),
        ("When a customer asks to pause their subscription, what should we do?", "pauses"),
    ]),
    (("kitchen",), [
        ("What should happen when a customer received a meal containing an allergen they declared?", "allergens"),
        ("What should the weekly packing report contain, and when is it due?", "packing report"),
        ("What numbers does the kitchen want to see in the packing report?", "packing numbers"),
        ("Which days do boxes go out, and can a delivery day be changed?", "delivery days"),
        ("What goes in a box, and how should meal swap requests be handled?", "what goes in a box"),
        ("What should the kitchen be told when a box went out with a mistake in it?", "box mistakes"),
        ("How are allergens declared on a subscription, and how do we check a meal against them?",
         "declared allergens"),
        ("What happens to a box when a customer skips or pauses after the cutoff?", "late skips"),
        ("What should happen when a box was never delivered?", "lost boxes"),
    ]),
    (("accounts", "finance"), [
        ("When should a customer get store credit instead of a refund to their card?", "credit or refund"),
        ("Which refunds need your approval, and where should we ask for it?", "approvals"),
        ("Are delivery and packing fees ever refunded?", "fees"),
        ("What should we do when a refund would be more than what is left to refund on the order?",
         "remaining amount"),
        ("What should we do when the payments system is down or a refund fails?", "payment failures"),
        ("Does store credit expire, and how is it used on the next box?", "credit use"),
        ("If you reject a refund, what should we tell the customer?", "rejected refunds"),
        # Run F: Aoife gave only 3 different answers and never her fallback; every question to her said
        # "refund", "credit" or "approval". These avoid those words (as Tomás's did without "office").
        ("What does the accounts team check every week?", "weekly checks"),
        ("What should we do when a customer says they were charged twice?", "double charges"),
        ("What happens to the money when a customer cancels before the box is packed?", "cancel money"),
        ("Which payments should never be made without you seeing them first?", "payments she sees"),
        ("How do you want the money side of a complaint written in the reply?", "money in replies"),
        ("Is there anything about vouchers, discounts or promotions we should know?", "vouchers"),
    ]),
    (("account-manager", "office"), [
        ("How are problems with office customers' orders handled differently from households?", "office customers"),
        ("Which customers do you look after, and how do we recognise them?", "his customers"),
        ("How do invoices and monthly billing work for your customers?", "invoices"),
        ("Do any of your customers have a contract price or a discount we must respect?", "contracts"),
        ("When a company orders meals for its whole team, what can it change and by when?", "team orders"),
        ("How should we write to your business customers, and should you be copied in?", "business replies"),
        ("What should the desk never do for your customers without asking you?", "limits"),
        ("Who should hear about it when one of your customers' deliveries goes wrong?", "who to tell"),
        ("What do your customers complain about most, and how do you want it handled?", "complaints"),
        ("If you haven't answered an approval request yet, what should the desk do meanwhile?",
         "pending approvals"),
        ("Do your customers get deliveries at a workplace with set delivery windows?", "delivery windows"),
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
