"""The handover agent: give it the PDF a retiring owner left for one client, and it does the handover.

Claude gets the whole PDF and a small set of tools, and decides on its own what to do with them:

  search_ledger     look up a payee in the ledger pages (rows parsed by code from the PDF)
  save_fact         write down something the owner knew, with the page and exact quote it came
                    from and a rule code can check. Code looks the quote up on that page and tests
                    the rule on the old ledger, and says so in the reply; a fact whose quote is not
                    on the page is kept but never used, so the agent has to fix it or drop it.
  delete_fact       drop a fact
  read_new_month    the first month after the sale, as the firm's software booked it
  check_month       plain code compares the month to the saved facts and lists what does not fit
  resolve           settle one problem: fix the booking (only the way the owner's rule says),
                    draft a question to the client (the way the owner worked with them), or leave
                    it for the accountant with a reason
  review_sources    a second reading pass: every line of the email and tax return pages, with the
                    facts that cite it, so the agent rereads each one (a line can say more than the
                    fact taken from it). finish is refused until it has been called.
  finish            hand back the result; refused while any problem is unsettled, or when a fact
                    changed after the last check_month

Nothing is booked or sent. Fixes and drafts are proposals the accountant approves.
Every step is reported to `on_event`, which the web page shows as it happens.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from . import checker, packet, reader
from .chart import ACCOUNTS

MODEL = reader.MODEL
RUNS_DIR = reader.ROOT / "agent_runs"
TODAY = "Tuesday, December 1, 2026"
MAX_TURNS = 40
PRICE = {"input": 4.0, "cache_write": 5.0, "cache_read": 0.20, "output": 20.0}  # $ per million tokens

SYSTEM = f"""You are taking over a client of an accounting practice that has just been sold. The \
owner is retiring. The PDF you are given is the handover packet he left for this client: his email \
with the client, the tax return he prepared, and the general ledger his bookkeeper kept. Today is \
{TODAY}. The first month after the sale (November 2026) has been booked by the new firm's software, \
which knows nothing the owner knew.

Your job is to finish this client's handover so the accountant only has to approve your work:

1. Write down what the owner knew that the new firm needs: facts that change how bank lines \
should be booked or checked (a payment to a person that is really a loan, a personal card paid from \
the business, a bill that is only partly business, a payment that should come every month, an \
amount that is normally stable, a rule the owner followed before paying certain people), and facts \
about how to work with the client (who to contact, how, when not to). Some are stated in an email \
or a preparer note; some only show as a consistent habit in the ledger (an unusual account, a memo \
the bookkeeper kept writing); some have ended or changed, so use the latest state. Do not turn a \
one-time event into a rule, and skip routine things any software gets right.
2. Check the new month against those facts, and settle every problem found.

You have tools for this. Use them in whatever order makes sense, and check your own work: when code \
says a quote was not found or a rule does not fit the old ledger, look again and fix or drop the fact.

Rules for save_fact:
- evidence: one to three places in the PDF. `page` is the page number printed in the footer. \
`quote` is an exact, word-for-word excerpt of that page, five to fifteen words, on one line of the \
page. For a habit in the ledger, quote two or three representative ledger rows (date, description \
and amount as printed).
- match_text: the statement text that identifies the lines the fact is about, copied from the ledger \
descriptions; code tests whether it appears (ignoring case) in a line's description. Make it \
specific enough to match only the lines meant (if two payees share a word, or two cards share a \
bank, include what tells them apart). "" for working_with_client and new_payee_check.
- account: for booking_rule, where matching lines belong; for new_payee_check, the account whose new \
payees the rule covers; otherwise "". Names from this chart only: {", ".join(ACCOUNTS)}.
- active_until: last date (YYYY-MM-DD) the arrangement applies if it ends or ended, else "". Record \
ended arrangements too: a later payment to the same payee is exactly what should be questioned.
- cadence/due_months (expected_payment): monthly, or quarterly with the month numbers it is due; \
none and [] otherwise. expected_amount/tolerance_pct: the current normal amount and how far from it \
is still normal, in percent (0 when not used). except_months: month numbers when the usual pattern \
does not apply. business_pct (business_share), min_amount (new_payee_check): 0 when not used.
- confidence: 0 to 1, how sure you are the fact is true now. Be honest rather than complete.

Rules for resolve:
- fix_booking only when the owner's rule says exactly what the booking should be (a wrong account, \
or a business share). Code will refuse a fix that does not follow the saved fact.
- ask_client when only the client can answer (a payment that should have ended, a missing payment, \
an unusual amount, a new payee that needs paperwork). Write the message the way the owner worked \
with this client: the right person, the channel they use, a day and time they want to be \
contacted, and anything else the packet says about them. Plain, short, friendly, one question, \
signed as the new firm. Nothing is sent; the accountant approves it.
- leave_for_accountant when it needs a judgment you should not make, with the reason.

Before you finish, call review_sources and reread every line it returns, including the ones a fact already cites: one sentence can hold two rules, and a fact you missed means a problem you miss. Save anything new, then run check_month again and settle what it finds.

When every problem is settled, call finish with a short summary for the accountant."""


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_INTS = {"type": "array", "items": {"type": "integer"}}
_FACT_PROPS = {
    "summary": {"type": "string", "description": "One or two plain sentences an accountant reads in five seconds."},
    "kind": {"type": "string", "enum": reader.KINDS},
    "evidence": {"type": "array", "items": _obj({"page": {"type": "integer"}, "quote": {"type": "string"}})},
    "match_text": {"type": "string"},
    "direction": {"type": "string", "enum": ["money_in", "money_out", "either"]},
    "account": {"type": "string", "enum": ACCOUNTS + [""]},
    "active_until": {"type": "string"},
    "cadence": {"type": "string", "enum": ["none", "monthly", "quarterly"]},
    "due_months": _INTS,
    "expected_amount": {"type": "number"},
    "tolerance_pct": {"type": "number"},
    "except_months": _INTS,
    "business_pct": {"type": "integer"},
    "min_amount": {"type": "number"},
    "confidence": {"type": "number"},
    "replaces": {"type": "string", "description": "Id of a saved fact this one corrects, or \"\"."},
}

TOOLS = [
    {"name": "search_ledger", "strict": True,
     "description": "Search the ledger pages of the packet for lines whose description contains the text "
                    "(ignoring case). Returns how many lines match, how they were booked, typical amount, "
                    "first and last date, and up to 30 of the lines with their page numbers.",
     "input_schema": _obj({"text": {"type": "string"}})},
    {"name": "save_fact", "strict": True,
     "description": "Write down one thing the owner knew. Code looks up each quote on its page and tests the "
                    "rule on the old ledger, and replies with what it found. Only facts whose quotes are all "
                    "found are used to check the new month.",
     "input_schema": _obj(_FACT_PROPS)},
    {"name": "delete_fact", "strict": True, "description": "Drop a saved fact.",
     "input_schema": _obj({"id": {"type": "string"}, "reason": {"type": "string"}})},
    {"name": "read_new_month", "strict": True,
     "description": "The new month's bank lines for this client, as the new firm's software booked them "
                    "(account and business share).",
     "input_schema": _obj({})},
    {"name": "check_month", "strict": True,
     "description": "Plain code compares the new month to every usable saved fact and lists the problems, each "
                    "with an id. Run it again after changing facts; problems are re-listed.",
     "input_schema": _obj({})},
    {"name": "resolve", "strict": True,
     "description": "Settle one problem from check_month. Use \"\" and 0 for fields that do not apply, and "
                    "channel none with empty text when there is no message.",
     "input_schema": _obj({
         "problem_id": {"type": "string"},
         "action": {"type": "string", "enum": ["fix_booking", "ask_client", "leave_for_accountant"]},
         "new_account": {"type": "string", "enum": ACCOUNTS + [""]},
         "business_pct": {"type": "integer"},
         "reason": {"type": "string", "description": "One sentence for the accountant."},
         "message": _obj({"to": {"type": "string"},
                          "channel": {"type": "string", "enum": ["email", "text", "phone call", "none"]},
                          "send_on": {"type": "string", "description": "When to send or call, e.g. Monday Dec 7, morning."},
                          "text": {"type": "string"}}),
     })},
    {"name": "review_sources", "strict": True,
     "description": "Every line of the packet's email and tax return pages, each with the ids of the saved facts "
                    "that quote it. Use it to reread everything before finishing.",
     "input_schema": _obj({})},
    {"name": "finish", "strict": True,
     "description": "Hand the finished handover to the accountant. Refused while a problem is unsettled, "
                    "or if facts changed since the last check_month.",
     "input_schema": _obj({"summary": {"type": "string"}})},
]


class AgentError(RuntimeError):
    pass


def _clean(text: str) -> str:
    return reader._clean(text.replace("\u2014", "-"))


class Handover:
    """The state one run builds up, and the code behind each tool."""

    def __init__(self, pdf: bytes, firm_dir: Path = reader.FIRM_DIR):
        self.parsed = packet.read_packet(pdf, firm_dir)
        self.pages = [_clean(p) for p in self.parsed["pages"]]
        self.ledger = self.parsed["ledger"]
        self.cid = self.parsed["client_id"]
        self.firm = reader.firm(firm_dir)
        self.month = reader.load_client(self.cid, firm_dir)["month"] if self.cid else []
        self.facts: dict[str, dict] = {}
        self.deleted: list[dict] = []
        self.problems: dict[str, dict] = {}
        self.resolutions: dict[str, dict] = {}
        self.checked = False
        self.reviewed = False
        self.summary = ""
        self._n = 0
        self._p = 0

    # ---- helpers
    def _verify(self, evidence: list[dict]) -> list[dict]:
        out = []
        for ev in evidence:
            q = _clean(ev.get("quote", ""))
            found = None
            for p in (ev["page"], ev["page"] - 1, ev["page"] + 1):
                if q and len(q) >= 8 and 1 <= p <= len(self.pages) and q in self.pages[p - 1]:
                    found = p
                    break
            out.append({"page": ev["page"], "quote": ev.get("quote", ""), "found": found is not None, "found_page": found})
        return out

    def usable(self) -> list[dict]:
        return [f for f in self.facts.values() if f["verified"]]

    def _drop(self, fid: str, why: str) -> None:
        """Remove a fact, and the problems it raised along with their resolutions."""
        fact = self.facts.pop(fid)
        self.deleted.append({**fact, "why": why})
        self.problems = {p: v for p, v in self.problems.items() if v["fact"] != fid}
        self.resolutions = {p: v for p, v in self.resolutions.items() if p in self.problems}
        self._check_is_stale(fact)

    def _check_is_stale(self, fact: dict) -> None:
        """A changed fact means the last check no longer covers the facts, if the check uses that fact."""
        if fact["verified"] and fact["kind"] in checker.ACTIONABLE:
            self.checked = False

    # ---- tools
    def search_ledger(self, text: str) -> dict:
        key = checker.norm(text)
        rows = [r for r in self.ledger if key and key in checker.norm(r["description"])]
        accounts: dict[str, int] = {}
        for r in rows:
            accounts[r["account"]] = accounts.get(r["account"], 0) + 1
        bt = reader.backtest({"kind": "", "match_text": text}, self.ledger) if rows else {"matched": 0}
        return {"matches": len(rows), "booked_as": accounts, **{k: v for k, v in bt.items() if k != "matched"},
                "lines": [{k: r[k] for k in ("date", "description", "amount", "account", "memo", "page")} for r in rows[:30]]}

    def save_fact(self, **f: Any) -> dict:
        replaces = f.pop("replaces", "")
        if replaces and replaces in self.facts:
            self._drop(replaces, "replaced by a corrected fact")
        self._n += 1
        fid = f"fact-{self._n}"
        f["match_text"] = f.get("match_text", "").strip()
        f["evidence"] = self._verify(f.get("evidence", []))
        f["verified"] = bool(f["evidence"]) and all(e["found"] for e in f["evidence"])
        f["backtest"] = reader.backtest(f, self.ledger)
        f["id"] = fid
        self.facts[fid] = f
        self._check_is_stale(f)
        notes = []
        for e in f["evidence"]:
            if not e["found"]:
                notes.append(f"Quote not found on page {e['page']}: \"{e['quote']}\". Copy it exactly from that page, "
                             f"or this fact cannot be used.")
        bt = f["backtest"]
        if f["match_text"] and bt.get("matched", 0) == 0:
            notes.append(f"match_text \"{f['match_text']}\" matches no ledger line, so it will never match a bank line.")
        if f["kind"] == "booking_rule" and f.get("account") and bt.get("matched"):
            notes.append(f"The bookkeeper booked {bt.get('same_account', 0)} of {bt['matched']} matching lines to {f['account']}.")
        return {"id": fid, "usable": f["verified"],
                "evidence": [{"page": e["page"], "found": e["found"]} for e in f["evidence"]],
                "old_ledger": bt, "notes": notes}

    def delete_fact(self, id: str, reason: str) -> dict:  # noqa: A002
        if id not in self.facts:
            return {"error": f"no saved fact {id}"}
        self._drop(id, reason)
        return {"deleted": id}

    def read_new_month(self) -> dict:
        if not self.cid:
            return {"error": "This packet is not for a client the firm has books for, so there is no new month to check."}
        return {"client": next(c["name"] for c in self.firm["clients"] if c["id"] == self.cid),
                "month": self.firm["month"],
                "lines": [{"line": ln["id"], "date": ln["date"], "description": ln["desc"], "amount": ln["amount"],
                           "booked_as": ln["ai_account"], "business_pct": ln["ai_business_pct"]} for ln in self.month]}

    def check_month(self) -> dict:
        if not self.cid:
            return {"error": "No new month for this packet."}
        flags = checker.check_month(self.usable(), self.month, self.ledger, self.firm["month"])
        old = self.problems
        self.problems = {}
        lines = {ln["id"]: ln for ln in self.month}
        for fl in flags:
            key = f"{fl['fact']}|{fl['line']}|{fl['type']}"
            pid = next((p for p, v in old.items() if v["key"] == key), None)
            if not pid:
                self._p += 1
                pid = f"P{self._p}"
            ln = lines.get(fl["line"]) if fl["line"] else None
            self.problems[pid] = {**fl, "id": pid, "key": key,
                                  "line_detail": None if not ln else {"date": ln["date"], "description": ln["desc"],
                                                                      "amount": ln["amount"], "booked_as": ln["ai_account"],
                                                                      "business_pct": ln["ai_business_pct"]}}
        self.resolutions = {p: r for p, r in self.resolutions.items() if p in self.problems}
        self.checked = True
        return {"problems": [{"id": p["id"], "type": p["type"], "fact": p["fact"],
                              "fact_summary": self.facts[p["fact"]]["summary"], "text": p["text"],
                              "line": p["line"], "line_detail": p["line_detail"],
                              "settled": p["id"] in self.resolutions} for p in self.problems.values()],
                "usable_facts": len(self.usable()), "unusable_facts": len(self.facts) - len(self.usable())}

    def resolve(self, problem_id: str, action: str, new_account: str, business_pct: int, reason: str,
                message: dict) -> dict:
        p = self.problems.get(problem_id)
        if not p:
            return {"error": f"no open problem {problem_id}; run check_month to see the current list"}
        fact = self.facts[p["fact"]]
        if action == "fix_booking":
            if p["type"] == "account":
                if new_account != fact.get("account"):
                    return {"error": f"refused: the owner's rule ({fact['id']}) says {fact.get('account')}, not {new_account or 'nothing'}"}
            elif p["type"] == "share":
                if business_pct != fact.get("business_pct"):
                    return {"error": f"refused: the owner's rule says {fact.get('business_pct')}% business"}
            else:
                return {"error": f"refused: a '{p['type']}' problem cannot be fixed from the owner's rule alone; ask the client or leave it for the accountant"}
            message = {"to": "", "channel": "none", "send_on": "", "text": ""}
        elif action == "ask_client":
            if message.get("channel") == "none" or not message.get("text", "").strip():
                return {"error": "ask_client needs a message: who, which channel, when, and the text"}
        elif not reason.strip():
            return {"error": "say why it is left for the accountant"}
        self.resolutions[problem_id] = {"problem": problem_id, "action": action, "new_account": new_account,
                                        "business_pct": business_pct, "reason": reason, "message": message}
        left = [x for x in self.problems if x not in self.resolutions]
        return {"settled": problem_id, "still_open": left}

    def review_sources(self) -> dict:
        ledger_pages = {r["page"] for r in self.ledger}
        out = []
        for pno, raw in enumerate(self.parsed["pages"], 1):
            if pno == 1 or pno in ledger_pages:
                continue
            for line in raw.splitlines():
                text = line.strip()
                if len(text) < 15 or text.startswith(("From:", "To:", "Date:")) or "handover packet" in text:
                    continue
                c = _clean(text)
                cited = [f["id"] for f in self.facts.values()
                         if any(_clean(e["quote"]) and (_clean(e["quote"]) in c or c in _clean(e["quote"]))
                                for e in f["evidence"])]
                out.append({"page": pno, "line": text, "cited_by": cited})
        self.reviewed = True
        return {"lines": out, "uncited": sum(1 for x in out if not x["cited_by"])}

    def finish(self, summary: str) -> dict:
        if not self.reviewed:
            return {"error": "refused: call review_sources and reread the packet first"}
        if self.cid and not self.checked:
            return {"error": "refused: run check_month first; it has not been run since the facts last changed"}
        left = [x for x in self.problems if x not in self.resolutions]
        if left:
            return {"error": f"refused: still open: {', '.join(left)}"}
        self.summary = summary
        return {"finished": True}

    def snapshot(self) -> dict:
        return {"client_id": self.cid, "pages": len(self.pages), "ledger_rows": len(self.ledger),
                "facts": list(self.facts.values()), "deleted": self.deleted,
                "problems": list(self.problems.values()), "resolutions": list(self.resolutions.values()),
                "month": self.month, "summary": self.summary}


# --------------------------------------------------------------------------- the loop


def _event_for(name: str, args: dict, result: dict, h: Handover) -> dict:
    """A short line for the page about one tool call."""
    ev: dict[str, Any] = {"type": "tool", "name": name, "ok": "error" not in result}
    if name == "search_ledger":
        ev["text"] = f"Searched the ledger for \u201c{args['text']}\u201d: {result['matches']} lines"
        if result.get("booked_as"):
            ev["text"] += " (" + ", ".join(f"{n} {a}" for a, n in result["booked_as"].items()) + ")"
    elif name == "save_fact":
        f = h.facts.get(result.get("id", ""), {})
        ev.update(fact=f.get("id"), kind=f.get("kind"), usable=result.get("usable"),
                  text=f.get("summary", ""), pages=sorted({e["page"] for e in f.get("evidence", [])}),
                  notes=result.get("notes", []), replaces=args.get("replaces", ""))
    elif name == "delete_fact":
        ev["text"] = f"Dropped {args['id']}: {args['reason']}"
    elif name == "read_new_month":
        ev["text"] = result.get("error") or f"Opened {result['client']}'s November books: {len(result['lines'])} lines"
    elif name == "check_month":
        ev["text"] = result.get("error") or f"Checked November: {len(result['problems'])} problems"
        ev["problems"] = [{"id": p["id"], "type": p["type"], "text": p["text"],
                           "line": p["line_detail"]} for p in result.get("problems", [])]
    elif name == "resolve":
        p = h.problems.get(args["problem_id"], {})
        ev.update(action=args["action"], problem=args["problem_id"], reason=args["reason"], line=p.get("line_detail"),
                  problem_type=p.get("type"), new_account=args["new_account"], business_pct=args["business_pct"],
                  message=args["message"] if args["action"] == "ask_client" else None)
    elif name == "review_sources":
        ev["text"] = f"Reread the email and tax return: {len(result['lines'])} lines, {result['uncited']} not used by any fact"
    elif name == "finish":
        ev["text"] = args["summary"]
    if "error" in result:
        ev["error"] = result["error"]
    return ev


def _cost(u: dict) -> float:
    return round(sum(u[k] * PRICE[k] for k in PRICE) / 1e6, 3)


def run(pdf: bytes, on_event: Callable[[dict], None] = lambda e: None, firm_dir: Path = reader.FIRM_DIR) -> dict:
    """Run the agent on one PDF. Returns the recording: every event, the final state, usage and cost."""
    import anthropic

    started = time.time()
    events: list[dict] = []

    def emit(ev: dict) -> None:
        ev = {"t": round(time.time() - started, 1), **ev}
        events.append(ev)
        on_event(ev)

    h = Handover(pdf, firm_dir)
    client_name = next((c["name"] for c in h.firm["clients"] if c["id"] == h.cid), "")
    emit({"type": "start", "pages": len(h.pages), "ledger_rows": len(h.ledger), "client": client_name,
          "text": f"Got a {len(h.pages)}-page PDF" + (f" for {client_name}" if client_name else "")})

    api = anthropic.Anthropic()
    messages: list[Any] = [{"role": "user", "content": [
        {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                        "data": base64.standard_b64encode(pdf).decode()},
         "title": "Handover packet", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "Here is the handover packet. Finish this client's handover."},
    ]}]
    usage = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
    finished = False
    nudged = False
    for _turn in range(MAX_TURNS):
        try:
            resp = api.beta.messages.create(
                model=MODEL, max_tokens=16000, system=SYSTEM, tools=TOOLS, messages=messages,
                thinking={"type": "adaptive", "display": "summarized"}, output_config={"effort": "medium"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except anthropic.APIError as exc:
            emit({"type": "error", "text": f"The API call failed: {getattr(exc, 'message', exc)}"})
            break
        u = resp.usage
        usage["input"] += u.input_tokens
        usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
        usage["output"] += u.output_tokens
        if resp.stop_reason == "refusal":
            emit({"type": "error", "text": "The model declined the request."})
            break
        messages.append({"role": "assistant", "content": resp.content})  # unchanged, thinking included
        results = []
        for block in resp.content:
            if block.type == "thinking" and (block.thinking or "").strip():
                emit({"type": "thinking", "text": block.thinking.strip()})
            elif block.type == "text" and block.text.strip():
                emit({"type": "say", "text": block.text.strip()})
            elif block.type == "tool_use":
                fn = getattr(h, block.name, None) if block.name in {t["name"] for t in TOOLS} else None
                try:
                    result = fn(**block.input) if fn else {"error": f"unknown tool {block.name}"}
                except (TypeError, KeyError) as exc:
                    result = {"error": f"bad input: {exc}"}
                emit(_event_for(block.name, block.input, result, h))
                if block.name == "finish" and result.get("finished"):
                    finished = True
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": json.dumps(result), "is_error": "error" in result})
        if finished:
            break
        if results:
            messages.append({"role": "user", "content": results})
        elif resp.stop_reason == "max_tokens":
            emit({"type": "error", "text": "The answer was cut off at the output limit."})
            break
        elif not nudged:
            nudged = True
            messages.append({"role": "user", "content": "Keep going until the handover is finished, then call finish."})
        else:
            break
    if not finished and not any(e["type"] == "error" for e in events):
        emit({"type": "error", "text": "Stopped before the handover was finished."})
    result = {"model": MODEL, "pdf_sha256": hashlib.sha256(pdf).hexdigest(), "finished": finished,
              "seconds": round(time.time() - started, 1), "usage": usage, "cost_usd": _cost(usage),
              "events": events, "state": h.snapshot()}
    emit({"type": "done", "finished": finished, "seconds": result["seconds"], "cost_usd": result["cost_usd"],
          "summary": h.summary})
    result["events"] = events
    return result


def save_run(result: dict, cid: str, runs_dir: Path = RUNS_DIR) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = runs_dir / f"{cid}.json"
    path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return path


__all__ = ["AgentError", "Handover", "RUNS_DIR", "SYSTEM", "TOOLS", "run", "save_run"]
