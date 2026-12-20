"""Score Claude's memory against what was planted in the invented firm (firm/truth.json).

Two questions, both answered from the truth file, which nothing else reads:

  1. Did Claude write down what the owner knew?  For each planted fact, is there a matching fact
     in Claude's memory, and is its rule right (account, business share, end date, season)?
  2. Does the memory catch November's problems?  Run the checker with Claude's verified facts and
     count the planted November problems it flags, and the flags it raises on lines that were fine.

The baseline is what the firm has without a memory: the generic categorizer's November books,
accepted as they are. That catches nothing, by construction; the point of the number is what a
memory adds on top of good categorization.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import checker, reader


def _truth(firm_dir: Path) -> dict:
    return json.loads((firm_dir / "truth.json").read_text(encoding="utf-8"))


def find_fact(truth_fact: dict, facts: list[dict]) -> dict | None:
    key = truth_fact["key"]
    if truth_fact["kind"] == "working_with_client":
        hits = [f for f in facts if key.lower() in f["summary"].lower()]
        hits.sort(key=lambda f: f["kind"] != "working_with_client")
        return hits[0] if hits else None
    if truth_fact["kind"] == "new_payee_check":
        hits = [f for f in facts if f["kind"] == "new_payee_check"]
        return hits[0] if hits else None
    k = checker.norm(key)
    hits = [f for f in facts if f.get("match_text") and k in checker.norm(f["match_text"])]
    same_kind = [f for f in hits if f["kind"] == truth_fact["kind"]]
    return (same_kind or hits or [None])[0]


def rule_right(truth_fact: dict, fact: dict, all_facts: list[dict]) -> bool:
    kind = truth_fact["kind"]
    if kind == "working_with_client":
        return True
    related = [f for f in all_facts if f is fact or (f.get("match_text") and checker.norm(truth_fact["key"])
                                                    in checker.norm(f["match_text"]))]
    if kind == "booking_rule":
        ok = any(f["kind"] == "booking_rule" and f.get("account") == truth_fact["account"] for f in related)
        if truth_fact.get("active_until"):
            ok = ok and any(f.get("active_until", "")[:7] == truth_fact["active_until"][:7] for f in related)
        return ok
    if kind == "business_share":
        return any(f.get("business_pct") == truth_fact["business_pct"] for f in related)
    if kind == "expected_payment":
        return any(f["kind"] == "expected_payment" and f.get("cadence") == truth_fact["cadence"] for f in related)
    if kind == "usual_amount":
        good = [f for f in related if f["kind"] == "usual_amount"
                and abs(float(f.get("expected_amount") or 0) - truth_fact["amount"]) <= truth_fact["amount"] * 0.1]
        need = set(truth_fact.get("except_months", []))
        return any(need <= set(f.get("except_months") or []) for f in good)
    if kind == "new_payee_check":
        return fact.get("account") == truth_fact["account"]
    return False


def score(readings: dict[str, dict], firm_dir: Path = reader.FIRM_DIR) -> dict:
    truth = _truth(firm_dir)
    month = truth["month"]
    rows, totals = [], {"facts": 0, "found": 0, "rule_right": 0, "claude_facts": 0, "verified": 0,
                        "problems": 0, "caught": 0, "false_flags": 0, "flags": 0}
    for cid, t in truth["clients"].items():
        client = reader.load_client(cid, firm_dir)
        facts = reader.memory_for(cid, readings.get(cid, {"facts": []}), client)
        used = [f for f in facts if f["verified"]]
        flags = checker.check_month(used, client["month"], client["history"], month)
        flagged_lines = {fl["line"] for fl in flags if fl["line"]}
        missing_flags = [fl for fl in flags if fl["line"] is None]
        by_id = {f["id"]: f for f in facts}

        fact_rows = []
        for tf in t["facts"]:
            hit = find_fact(tf, facts)
            fact_rows.append({"kind": tf["kind"], "summary": tf["summary"], "found": hit is not None,
                              "rule_right": bool(hit) and rule_right(tf, hit, facts),
                              "claude": hit["summary"] if hit else None})

        expected_lines, expected_missing, problem_rows = set(), [], []
        for e in t["expected_flags"]:
            if "missing" in e:
                caught = any(checker.norm(e["missing"]) in checker.norm(by_id[fl["fact"]].get("match_text", ""))
                             for fl in missing_flags)
                expected_missing.append(e["missing"])
                problem_rows.append({"what": f"missing: {e['missing']}", "why": e["why"], "caught": caught})
            else:
                for lid in e["ids"]:
                    expected_lines.add(lid)
                    problem_rows.append({"what": lid, "why": e["why"], "caught": lid in flagged_lines})
        false_lines = flagged_lines - expected_lines
        false_missing = [fl for fl in missing_flags
                         if not any(checker.norm(m) in checker.norm(by_id[fl["fact"]].get("match_text", ""))
                                    for m in expected_missing)]
        n_false = len(false_lines) + len(false_missing)
        flags_raised = len(flagged_lines) + len(missing_flags)

        rows.append({"client": cid, "facts": fact_rows, "problems": problem_rows,
                     "false_flags": sorted(false_lines) + [f"missing via {fl['fact']}" for fl in false_missing],
                     "claude_facts": len(facts), "verified": len(used), "error": readings.get(cid, {}).get("error")})
        totals["facts"] += len(fact_rows)
        totals["found"] += sum(r["found"] for r in fact_rows)
        totals["rule_right"] += sum(r["rule_right"] for r in fact_rows)
        totals["claude_facts"] += len(facts)
        totals["verified"] += len(used)
        totals["problems"] += len(problem_rows)
        totals["caught"] += sum(r["caught"] for r in problem_rows)
        totals["false_flags"] += n_false
        totals["flags"] += flags_raised
    return {"month": month, "totals": totals, "clients": rows}


def oracle_readings(firm_dir: Path = reader.FIRM_DIR) -> dict[str, dict]:
    """The planted facts written as a memory, with evidence that passes. A check of the checker:
    with perfect memory, every planted problem should be caught and nothing else flagged."""
    truth = _truth(firm_dir)
    out = {}
    for cid, t in truth["clients"].items():
        client = reader.load_client(cid, firm_dir)
        first = client["files"]["emails.txt"][0]
        facts = []
        for tf in t["facts"]:
            kind = tf["kind"]
            facts.append({
                "summary": tf["summary"], "kind": kind,
                "evidence": [{"file": "emails.txt", "line": 1, "quote": first[:30]}],
                "match_text": "" if kind in ("working_with_client", "new_payee_check") else tf["key"],
                "direction": "either", "account": tf.get("account", ""),
                "active_until": tf.get("active_until", ""), "cadence": tf.get("cadence", "none"),
                "due_months": [], "expected_amount": tf.get("amount", 0), "tolerance_pct": 15,
                "except_months": tf.get("except_months", []), "business_pct": tf.get("business_pct", 0),
                "min_amount": 600 if kind == "new_payee_check" else 0, "confidence": 1,
            })
        out[cid] = {"facts": facts}
    return out


def report(result: dict) -> str:
    t = result["totals"]
    lines = [
        f"Claude wrote {t['claude_facts']} facts; {t['verified']} had every quote found on the line cited.",
        f"Planted facts found: {t['found']}/{t['facts']}  (rule exactly right: {t['rule_right']}/{t['facts']})",
        f"November problems caught: {t['caught']}/{t['problems']}  (generic categorizer alone: 0/{t['problems']})",
        f"Flags on lines that were fine: {t['false_flags']} of {t['flags']} flags raised",
        "",
    ]
    for c in result["clients"]:
        lines.append(f"[{c['client']}] facts {c['claude_facts']} (verified {c['verified']})"
                     + (f"  ERROR: {c['error']}" if c.get("error") else ""))
        for f in c["facts"]:
            mark = "ok " if f["rule_right"] else ("~  " if f["found"] else "MISS")
            lines.append(f"   {mark} {f['kind']:<20} {f['summary']}")
        for p in c["problems"]:
            lines.append(f"   {'caught' if p['caught'] else 'MISSED':<7} {p['what']}: {p['why']}")
        for ff in c["false_flags"]:
            lines.append(f"   false  {ff}")
    return "\n".join(lines)
