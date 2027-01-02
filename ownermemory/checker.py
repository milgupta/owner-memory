"""Plain code that checks a month of books against a client's memory. No model is involved here.

A memory is a list of facts. Each fact carries a small rule (which statement lines it is about,
and what should be true of them). This module applies those rules mechanically:

  booking_rule        lines matching the text should be booked to `account`; after
                      `active_until`, any matching line is flagged because the arrangement ended
  expected_payment    a matching line should appear this month (monthly, or quarterly in
                      `due_months`), unless the month is in `except_months`; if the fact gives
                      an `expected_amount`, the payment should also be that amount, within
                      `tolerance_pct` (0 means exactly), and not arrive more often in a
                      month than it ever did in the old books
  usual_amount        matching lines should be within `tolerance_pct` of `expected_amount`,
                      except in `except_months`
  business_share      matching lines are only `business_pct` percent business, so a line booked
                      100% business is flagged
  new_payee_check     a line booked to `account`, at least `min_amount`, to a payee never seen in
                      the old books, is flagged
  working_with_client nothing to check; shown to the accountant

Facts are used only when their evidence was found in the owner's files (see reader.verify) and
the accountant has not rejected them.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

ACTIONABLE = {"booking_rule", "expected_payment", "usual_amount", "business_share", "new_payee_check"}


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9&@ ]", " ", text.upper())).strip()


def payee_key(desc: str) -> str:
    """Statement text with check numbers, card digits and transfer words removed, to compare payees."""
    t = norm(desc)
    t = re.sub(r"\b(CHECK|ZELLE TO|ZELLE FROM|ONLINE TRANSFER TO|ACH|PMT|PAYMENT|PAYMENTS)\b", " ", t)
    t = re.sub(r"\b\d+\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def matches(fact: dict, desc: str) -> bool:
    text = norm(fact.get("match_text", ""))
    return bool(text) and text in norm(desc)


def _direction_ok(fact: dict, amount: float) -> bool:
    d = fact.get("direction", "either")
    return d == "either" or (d == "money_in" and amount > 0) or (d == "money_out" and amount < 0)


def money(x: float) -> str:
    return f"${abs(x):,.2f}"


def _wrong_amounts(fact: dict, hits: list[dict]) -> list[dict]:
    """The lines of an expected payment that are not the amount the fact gives, if it gives one."""
    exp = float(fact.get("expected_amount") or 0)
    # Unlike usual_amount, no tolerance means a fixed amount. A dollar covers rounding.
    slack = max(1.0, exp * float(fact.get("tolerance_pct") or 0) / 100)

    def right(amount: float) -> bool:
        return abs(abs(amount) - exp) <= slack

    if exp <= 0 or right(sum(ln["amount"] for ln in hits)):  # one payment, or one paid in parts
        return []
    return [ln for ln in hits if not right(ln["amount"])]


def _extra_payments(fact: dict, hits: list[dict], history: list[dict], month: str) -> list[dict]:
    """Payments of a fixed amount beyond the most the old books show in one month, latest last.

    The old books decide how often is normal, because some payees are paid twice a month on purpose.
    Without old payments to compare with, nothing is said.
    """
    exp = float(fact.get("expected_amount") or 0)
    if exp <= 0 or len(hits) < 2:
        return []
    per_month = Counter(h["date"][:7] for h in history
                        if matches(fact, h["description"]) and _direction_ok(fact, h["amount"]))
    if not per_month:
        return []
    allowed = max(per_month.values())
    y, m = (int(p) for p in month.split("-"))
    before = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
    if fact.get("cadence") == "monthly" and before not in per_month and any(h["date"][:7] == before for h in history):
        allowed += 1  # last month's payment came late
    wrong = {ln["id"] for ln in _wrong_amounts(fact, hits)}
    full = sorted((ln for ln in hits if ln["id"] not in wrong), key=lambda ln: ln["date"])
    if len(full) < 2 or abs(sum(ln["amount"] for ln in full)) < 1.5 * exp:  # one payment, paid in parts
        return []
    return full[allowed:]


def check_month(facts: Iterable[dict], month_lines: list[dict], history: list[dict], month: str) -> list[dict]:
    """Return flags. Each flag names the fact that raised it and, unless it is about a missing
    payment, the line it is about."""
    y, m = (int(p) for p in month.split("-"))
    seen_payees = {payee_key(h["description"]) for h in history}
    flags: list[dict] = []
    for fact in facts:
        kind = fact["kind"]
        if kind not in ACTIONABLE:
            continue
        fid = fact["id"]
        hits = [ln for ln in month_lines if matches(fact, ln["desc"]) and _direction_ok(fact, ln["amount"])]
        except_months = set(fact.get("except_months") or [])

        if kind == "booking_rule":
            until = fact.get("active_until") or ""
            for ln in hits:
                if until and ln["date"] > until:
                    flags.append({"fact": fid, "line": ln["id"], "type": "ended",
                                  "text": f"The owner's records say this arrangement ended on {until}. "
                                          f"A new {money(ln['amount'])} payment needs a question before it is booked."})
                elif fact.get("account") and ln["ai_account"] != fact["account"]:
                    flags.append({"fact": fid, "line": ln["id"], "type": "account",
                                  "text": f"Booked as {ln['ai_account']}. The owner's records say {fact['account']}."})

        elif kind == "expected_payment":
            cadence = fact.get("cadence", "none")
            due = cadence == "monthly" or (cadence == "quarterly" and m in set(fact.get("due_months") or []))
            until = fact.get("active_until") or ""
            applies = due and m not in except_months and not (until and f"{month}-01" > until)
            if applies and not hits:
                flags.append({"fact": fid, "line": None, "type": "missing",
                              "text": "Expected this month and not on the statement."})
            elif applies:
                for ln in _wrong_amounts(fact, hits):
                    flags.append({"fact": fid, "line": ln["id"], "type": "amount",
                                  "text": f"{money(ln['amount'])} this month. The owner's records say it should "
                                          f"be {money(fact['expected_amount'])}."})
                for ln in _extra_payments(fact, hits, history, month):
                    flags.append({"fact": fid, "line": ln["id"], "type": "repeat",
                                  "text": f"Another {money(ln['amount'])} payment this month, more than the old books "
                                          f"show in any month. It may have been paid twice, or early for next month."})

        elif kind == "usual_amount":
            exp = float(fact.get("expected_amount") or 0)
            tol = float(fact.get("tolerance_pct") or 0) or 15.0
            if exp > 0 and m not in except_months:
                for ln in hits:
                    if abs(abs(ln["amount"]) - exp) > exp * tol / 100:
                        flags.append({"fact": fid, "line": ln["id"], "type": "amount",
                                      "text": f"{money(ln['amount'])} this month. It is usually about {money(exp)}."})

        elif kind == "business_share":
            pct = int(fact.get("business_pct") or 0)
            if 0 < pct < 100:
                for ln in hits:
                    if int(ln.get("ai_business_pct", 100)) >= 100:
                        flags.append({"fact": fid, "line": ln["id"], "type": "share",
                                      "text": f"Booked as 100% business. Only {pct}% is business; "
                                              f"the rest is the owner's personal share."})

        elif kind == "new_payee_check":
            acct = fact.get("account") or ""
            floor = float(fact.get("min_amount") or 0)
            for ln in month_lines:
                if acct and ln["ai_account"] != acct:
                    continue
                if abs(ln["amount"]) < floor or payee_key(ln["desc"]) in seen_payees:
                    continue
                flags.append({"fact": fid, "line": ln["id"], "type": "new_payee",
                              "text": "First payment to this payee. The owner's rule applies here."})
    return flags
