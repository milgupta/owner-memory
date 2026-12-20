"""Claude reads what the retiring owner left behind and writes a memory for each client.

The model's only job is reading: the owner's emails, the books his bookkeeper kept and the tax
return he prepared. From those it writes down what someone taking over the client needs to know,
each fact with the exact lines it came from and a small rule that plain code can check.

The model never sees the new month's books and never decides whether a line is wrong. checker.py
does that, mechanically, using only facts that pass two checks done here in code:

  verify    every quote the model cites must actually appear on the line it names. A fact
            with a quote that cannot be found is kept for the accountant to look at, but it is
            not used to flag anything.
  backtest  each rule is run against the old books, so the accountant can see how many past
            lines it describes (for example "Dale booked 20 of 20 matching payments this way").

Each answer is saved in ai_cache/<client>.json with the SHA-256 of the request that produced it.
A later run that builds the same request reads the file and makes no network call, which is how
the demo, the hosted copy and the tests run without credentials.

This module never opens truth.json.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .chart import ACCOUNTS
from .checker import matches, norm

MODEL = "claude-opus-5-5"
ROOT = Path(__file__).resolve().parent.parent
FIRM_DIR = ROOT / "firm"
CACHE_DIR = ROOT / "ai_cache"
FILES = ("emails.txt", "return_2025.txt", "books.csv")
NOTE_FILE = "added_note.txt"
KINDS = ["booking_rule", "expected_payment", "usual_amount", "business_share", "new_payee_check",
         "working_with_client"]


class AIUnavailable(RuntimeError):
    """The model could not be asked, or its answer could not be used. One sentence a person can read."""


# --------------------------------------------------------------------------- the instructions

INSTRUCTIONS = """An accounting practice has just been sold. Its owner is retiring, and the new \
firm is taking over his clients. Over the years he learned things about each client that are \
written down nowhere except, indirectly, in what he left behind: his email with the client, the \
books his bookkeeper kept, and the tax return he prepared. Once he is gone, the new staff will see \
each month's bank lines categorized by software that knows none of it.

You are reading one client's files to write down what the owner knew, so it is not lost. Write \
the facts a careful accountant taking over this client would want on a card in front of them. Two \
kinds matter most:

1. Facts that change how bank lines should be booked or checked. Examples: a payment to a person \
that is really a loan repayment, a card that is the owner's personal card, a deposit that is a \
refund or a reimbursement rather than a sale, a bill that is only partly business, a payment that \
should arrive every month, an amount that is normally stable, a rule the owner followed before \
paying certain people.
2. Facts about how to work with the client: who to contact, how, and when not to.

Read all three files. Some facts are stated in an email or a preparer note. Some appear only as a \
consistent habit in the books (the same payee always booked to an unusual account, a memo the \
bookkeeper kept writing). Some were true once and have since ended or changed: say so, and use the \
latest state. Do not turn a one-time event into a rule (a single equipment purchase is not a \
pattern). Do not record routine things any software already gets right (sales deposits booked as \
sales, a supply vendor booked to supplies) unless the owner's files say something specific about \
them.

For every fact give:

- `summary`: one or two plain sentences an accountant can read in five seconds. No jargon \
beyond what an accountant would use.
- `evidence`: one to three places in the files that support it. `file` and `line` are the file \
name and the line number shown at the start of each line. `quote` is an exact, word-for-word \
excerpt of that line, five to fifteen words long. Code checks every quote against the line you \
name; a quote that is not on that line makes the fact unusable. For a habit seen in the books, \
cite two or three representative lines.
- the rule fields, used mechanically by code to check future months:
  - `kind`: one of booking_rule, expected_payment, usual_amount, business_share, \
new_payee_check, working_with_client.
  - `match_text`: the statement text that identifies the lines this fact is about. Code tests \
whether it appears (ignoring case) in a bank line's description. Copy it from the descriptions in \
the books. Make it specific enough to match only the lines meant: if two payees share a word, or \
two cards share a bank name, include what distinguishes them (a full name, card digits). Use "" \
for working_with_client and new_payee_check.
  - `direction`: money_in, money_out or either.
  - `account`: for booking_rule, the account matching lines belong in. For new_payee_check, the \
account whose new payees the rule covers. Otherwise "". Use names from the chart exactly.
  - `active_until`: the last date (YYYY-MM-DD) the arrangement applies, if the files say it ends \
or ended; otherwise "". If it already ended, still record the fact: a later payment to the same \
payee is exactly what the new staff should ask about.
  - `cadence` and `due_months` (expected_payment): monthly, or quarterly with the month numbers \
it is due; none otherwise, with [].
  - `expected_amount` and `tolerance_pct` (usual_amount, and expected_payment when the amount \
is fixed): the current normal amount and how far from it is still normal, in percent. 0 when not \
applicable.
  - `except_months`: month numbers (1-12) when the usual pattern does not apply, for example a \
seasonal business; otherwise [].
  - `business_pct` (business_share): the business percentage; otherwise 0.
  - `min_amount` (new_payee_check): the smallest payment the rule applies to; otherwise 0.
- `confidence`: from 0 to 1, how sure you are the fact is true now. A fact stated plainly by the \
client or in a preparer note, and consistent with the books, is high. A fact you inferred only \
from a pattern is lower. The accountant confirms or rejects every fact before it is relied on, so \
be honest rather than complete.

Only write facts the files support. If a client's files hold nothing beyond routine activity, \
return few facts or none."""


def _schema(files: list[str]) -> dict[str, Any]:
    def obj(props: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}

    ints = {"type": "array", "items": {"type": "integer"}}
    fact = obj({
        "summary": {"type": "string"},
        "kind": {"type": "string", "enum": KINDS},
        "evidence": {"type": "array", "items": obj({
            "file": {"type": "string", "enum": files},
            "line": {"type": "integer"},
            "quote": {"type": "string"},
        })},
        "match_text": {"type": "string"},
        "direction": {"type": "string", "enum": ["money_in", "money_out", "either"]},
        "account": {"type": "string", "enum": ACCOUNTS + [""]},
        "active_until": {"type": "string"},
        "cadence": {"type": "string", "enum": ["none", "monthly", "quarterly"]},
        "due_months": ints,
        "expected_amount": {"type": "number"},
        "tolerance_pct": {"type": "number"},
        "except_months": ints,
        "business_pct": {"type": "integer"},
        "min_amount": {"type": "number"},
        "confidence": {"type": "number"},
    })
    return obj({"facts": {"type": "array", "items": fact}})


# --------------------------------------------------------------------------- loading a client


def firm(firm_dir: Path = FIRM_DIR) -> dict:
    return json.loads((firm_dir / "firm.json").read_text(encoding="utf-8"))


def load_client(cid: str, firm_dir: Path = FIRM_DIR, note: str = "") -> dict:
    """Everything the owner left for one client, plus the new month's lines."""
    cdir = firm_dir / cid
    files = {name: (cdir / name).read_text(encoding="utf-8").splitlines() for name in FILES}
    if note.strip():
        files[NOTE_FILE] = note.strip().splitlines()
    with open(cdir / "books.csv", newline="", encoding="utf-8") as f:
        history = [{**r, "amount": float(r["amount"])} for r in csv.DictReader(f)]
    with open(cdir / "november.csv", newline="", encoding="utf-8") as f:
        month = [{**r, "amount": float(r["amount"]), "ai_business_pct": int(r["ai_business_pct"])}
                 for r in csv.DictReader(f)]
    info = next(c for c in firm(firm_dir)["clients"] if c["id"] == cid)
    return {"info": info, "files": files, "history": history, "month": month}


def build_message(client: dict, firm_info: dict) -> str:
    info = client["info"]
    parts = [
        f"Practice: {firm_info['name']}, sold by {firm_info['seller']} (closing date {firm_info['close_date']}).",
        f"Client: {info['name']} ({info['business']}; {info['entity']}). Contact on file: {info['contact']}.",
        "",
        "Chart of accounts used by the new firm: " + ", ".join(ACCOUNTS) + ".",
        "",
        "Each line below starts with its line number, then '|'. books.csv is the bookkeeper's ledger "
        f"from {firm_info['history'][0]} to {firm_info['history'][1]}: date, statement description, amount "
        "(positive = money in), the account it was booked to, and the bookkeeper's memo.",
    ]
    for name, lines in client["files"].items():
        parts += ["", f"===== {name} ====="]
        parts += [f"{i}|{text}" for i, text in enumerate(lines, 1)]
    return "\n".join(parts)


# --------------------------------------------------------------------------- calling the model


def _call(message: str, files: list[str]) -> tuple[dict, dict]:
    try:
        import anthropic
    except ImportError as exc:
        raise AIUnavailable("the anthropic package is not installed (pip install -r requirements-ai.txt)") from exc
    started = time.time()
    try:
        client = anthropic.Anthropic()
        # Streamed: a long answer can take minutes, and the SDK refuses long non-streaming calls.
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=32000,
            thinking={"type": "adaptive"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": _schema(files)}},
            system=INSTRUCTIONS,
            messages=[{"role": "user", "content": message}],
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise AIUnavailable("the API credentials were rejected") from exc
    except anthropic.RateLimitError as exc:
        raise AIUnavailable("rate limited by the API; wait a minute and try again") from exc
    except anthropic.BadRequestError as exc:
        raise AIUnavailable(f"the API rejected the request: {exc.message}") from exc
    except anthropic.APIStatusError as exc:
        raise AIUnavailable(f"the API returned an error ({exc.status_code})") from exc
    except anthropic.APIConnectionError as exc:
        raise AIUnavailable("could not reach the API (no network?)") from exc
    except Exception as exc:  # raised before any request when no credentials are configured
        if "api_key" in str(exc) or "auth" in str(exc).lower():
            raise AIUnavailable("no API credentials are configured") from exc
        raise
    if response.stop_reason == "refusal":
        raise AIUnavailable("the model declined the request")
    if response.stop_reason == "max_tokens":
        raise AIUnavailable("the answer was cut off at the output limit")
    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise AIUnavailable("the model returned no result")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AIUnavailable("the model's result was not valid JSON") from exc
    info = {"model": str(response.model), "seconds": round(time.time() - started, 1),
            "input_tokens": int(response.usage.input_tokens), "output_tokens": int(response.usage.output_tokens)}
    return data, info


def read_client(cid: str, offline: bool = False, firm_dir: Path = FIRM_DIR, note: str = "",
                cache_dir: Path = CACHE_DIR) -> dict:
    """Claude's raw reading of one client, from the cache when the request is unchanged."""
    client = load_client(cid, firm_dir, note)
    message = build_message(client, firm(firm_dir))
    files = list(client["files"])
    digest = hashlib.sha256((MODEL + INSTRUCTIONS + json.dumps(_schema(files)) + message).encode()).hexdigest()
    suffix = "" if not note.strip() else "-note-" + digest[:10]
    path = cache_dir / f"{cid}{suffix}.json"
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("request_sha256") == digest:
            return {**saved, "cached": True}
    if offline:
        raise AIUnavailable(f"no saved reading for {cid} matches the current files, and this run is offline")
    data, info = _call(message, files)
    saved = {"client": cid, "request_sha256": digest, "call": info, "facts": data["facts"], "note": note}
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    return {**saved, "cached": False}


def read_all(offline: bool = False, firm_dir: Path = FIRM_DIR, parallel: int = 8) -> dict[str, dict]:
    ids = [c["id"] for c in firm(firm_dir)["clients"]]
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        results = list(pool.map(lambda cid: _safe_read(cid, offline, firm_dir), ids))
    return dict(zip(ids, results))


def _safe_read(cid: str, offline: bool, firm_dir: Path) -> dict:
    try:
        return read_client(cid, offline, firm_dir)
    except AIUnavailable as exc:
        return {"client": cid, "error": str(exc), "facts": []}


# --------------------------------------------------------------------------- checks done in code


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')).strip().lower()


def verify(fact: dict, files: dict[str, list[str]]) -> list[dict]:
    """For each cited quote: was it found on the line named (or one line either side)?"""
    out = []
    for ev in fact.get("evidence", []):
        lines = files.get(ev["file"], [])
        quote = _clean(ev.get("quote", ""))
        found_at = None
        for ln in (ev["line"], ev["line"] - 1, ev["line"] + 1):
            if quote and 1 <= ln <= len(lines) and quote in _clean(lines[ln - 1]):
                found_at = ln
                break
        out.append({**ev, "found": found_at is not None, "found_line": found_at})
    return out


def backtest(fact: dict, history: list[dict]) -> dict:
    """What the rule says about the old books. Plain counts, for the accountant to judge."""
    if not fact.get("match_text"):
        return {"matched": 0}
    rows = [h for h in history if matches(fact, h["description"])]
    out: dict[str, Any] = {"matched": len(rows)}
    if not rows:
        return out
    out["first"], out["last"] = rows[0]["date"], rows[-1]["date"]
    if fact["kind"] == "booking_rule" and fact.get("account"):
        out["same_account"] = sum(1 for h in rows if h["account"] == fact["account"])
    amounts = [abs(h["amount"]) for h in rows]
    out["typical_amount"] = round(statistics.median(amounts), 2)
    out["months_seen"] = len({h["date"][:7] for h in rows})
    return out


def memory_for(cid: str, reading: dict, client: dict) -> list[dict]:
    """Claude's facts with ids, the evidence check and the backtest attached."""
    facts = []
    for i, raw in enumerate(reading.get("facts", []), 1):
        f = {**raw, "id": f"{cid}-{i}"}
        f["match_text"] = f.get("match_text", "").strip()
        f["evidence"] = verify(f, client["files"])
        f["verified"] = bool(f["evidence"]) and all(e["found"] for e in f["evidence"])
        f["backtest"] = backtest(f, client["history"])
        facts.append(f)
    return facts


__all__ = ["AIUnavailable", "INSTRUCTIONS", "MODEL", "backtest", "build_message", "firm", "load_client",
           "memory_for", "norm", "read_all", "read_client", "verify"]
