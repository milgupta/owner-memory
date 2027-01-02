"""Offline tests. None of them call the API: Claude's answers come from ai_cache/.

    python -m unittest discover tests
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from ownermemory import checker, evaluate, pipeline, reader, synth

ROOT = Path(__file__).resolve().parent.parent


def line(lid, desc, amount, account, pct=100, d="2026-11-10"):
    return {"id": lid, "date": d, "desc": desc, "amount": amount, "ai_account": account, "ai_business_pct": pct}


def fact(**kw):
    base = {"id": "t-1", "kind": "booking_rule", "match_text": "", "direction": "either", "account": "",
            "active_until": "", "cadence": "none", "due_months": [], "expected_amount": 0, "tolerance_pct": 0,
            "except_months": [], "business_pct": 0, "min_amount": 0}
    return {**base, **kw}


class FirmTests(unittest.TestCase):
    def test_build_is_deterministic(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            synth.build(Path(a))
            synth.build(Path(b))
            for name in ("ortiz/books.csv", "bella/november.csv", "truth.json"):
                self.assertEqual((Path(a) / name).read_text(), (Path(b) / name).read_text(), name)

    def test_committed_firm_matches_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            synth.build(Path(tmp))
            for cid in ("ortiz", "smile", "hartley"):
                for name in ("books.csv", "november.csv", "emails.txt", "return_2025.txt"):
                    self.assertEqual((Path(tmp) / cid / name).read_text(),
                                     (ROOT / "firm" / cid / name).read_text(), f"{cid}/{name}")

    def test_reader_never_opens_truth(self):
        for mod in ("reader.py", "checker.py", "pipeline.py", "server.py"):
            src = (ROOT / "ownermemory" / mod).read_text()
            code = "\n".join(l for l in src.splitlines() if not l.strip().startswith(("#", '"')))
            if mod == "pipeline.py":  # only the scorecard, after the memory is built
                self.assertIn('"truth.json").exists()', code)
                continue
            self.assertNotIn("truth.json", code.replace("never opens truth.json", ""), mod)


class CheckerTests(unittest.TestCase):
    def test_booking_rule_flags_wrong_account_only(self):
        f = fact(match_text="KEVIN ORTIZ", account="Loan payable")
        lines = [line("a", "ZELLE TO KEVIN ORTIZ", -1500, "Contractors"),
                 line("b", "ZELLE TO KEVIN ORTIZ", -1500, "Loan payable")]
        self.assertEqual([x["line"] for x in checker.check_month([f], lines, [], "2026-11")], ["a"])

    def test_ended_arrangement_flags_any_later_payment(self):
        f = fact(match_text="KEVIN ORTIZ", account="Loan payable", active_until="2026-08-31")
        out = checker.check_month([f], [line("a", "ZELLE TO KEVIN ORTIZ", -800, "Loan payable")], [], "2026-11")
        self.assertEqual(out[0]["type"], "ended")

    def test_specific_match_text_avoids_lookalike_payee(self):
        f = fact(match_text="HENRY SHIN", account="Loan payable")
        out = checker.check_month([f], [line("a", "HENRY SCHEIN DENTAL", -900, "Supplies")], [], "2026-11")
        self.assertEqual(out, [])

    def test_card_digits_separate_two_cards(self):
        f = fact(match_text="CARD 4417", account="Owner draw")
        lines = [line("a", "AMEX EPAYMENT ACH PMT CARD 1009", -500, "Supplies"),
                 line("b", "AMEX EPAYMENT ACH PMT CARD 4417", -700, "Supplies")]
        self.assertEqual([x["line"] for x in checker.check_month([f], lines, [], "2026-11")], ["b"])

    def test_direction_is_respected(self):
        f = fact(match_text="NORA BELL", direction="money_in", account="Rent")
        out = checker.check_month([f], [line("a", "ZELLE TO NORA BELL", -50, "Supplies")], [], "2026-11")
        self.assertEqual(out, [])

    def test_missing_monthly_payment(self):
        f = fact(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly")
        self.assertEqual(checker.check_month([f], [], [], "2026-11")[0]["type"], "missing")
        present = [line("a", "CHECK 1201 PINE PLAZA LLC", -2850, "Rent")]
        self.assertEqual(checker.check_month([f], present, [], "2026-11"), [])

    def test_expected_payment_of_the_wrong_amount(self):
        def flagged(*amounts, month="2026-11", **kw):
            f = fact(**{**dict(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly", expected_amount=2850), **kw})
            lines = [line(str(i), "CHECK 1201 PINE PLAZA LLC", a, "Rent") for i, a in enumerate(amounts)]
            return [(x["type"], x["line"]) for x in checker.check_month([f], lines, [], month)]

        self.assertEqual(flagged(-2850), [])
        self.assertEqual(flagged(-2850.4), [])                                 # rounding
        self.assertEqual(flagged(-2700), [("amount", "0")])                    # short
        self.assertEqual(flagged(-5700), [("amount", "0")])                    # doubled
        self.assertEqual(flagged(-2700, tolerance_pct=10), [])                 # the fact allows it
        self.assertEqual(flagged(-1425, -1425), [])                            # paid in two parts
        self.assertEqual(flagged(-2850, -2850), [])                            # e.g. wages twice a month
        self.assertEqual(flagged(-2850, -900), [("amount", "1")])
        self.assertEqual(flagged(-900, expected_amount=0), [])                 # the fact gives no amount
        self.assertEqual(flagged(-900, except_months=[11]), [])
        self.assertEqual(flagged(-900, active_until="2026-08-31"), [])         # a booking rule's job
        self.assertEqual(flagged(-900, cadence="quarterly", due_months=[1, 4, 6, 9]), [])
        self.assertEqual(flagged(-900, cadence="quarterly", due_months=[1, 4, 6, 9], month="2026-09"), [("amount", "0")])

    def test_fixed_payment_made_twice(self):
        def flagged(per_month, *days, amount=-2850, months=("08", "09", "10"), **kw):
            f = fact(**{**dict(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly", expected_amount=2850), **kw})
            old = [{"description": "CHECK 1100 PINE PLAZA LLC", "date": f"2026-{m}-{d:02d}", "amount": -2850, "account": "Rent"}
                   for m in months for d in range(1, per_month + 1)]
            old.append({"description": "ACME SUPPLY", "date": "2026-10-20", "amount": -5, "account": "Supplies"})
            lines = [line(str(d), "CHECK 1201 PINE PLAZA LLC", amount, "Rent", d=f"2026-11-{d:02d}") for d in days]
            return [(x["type"], x["line"]) for x in checker.check_month([f], lines, old, "2026-11")]

        self.assertEqual(flagged(1, 1), [])
        self.assertEqual(flagged(1, 9, 1), [("repeat", "9")])                  # the later one, in any order
        self.assertEqual(flagged(1, 1, 2, 9), [("repeat", "2"), ("repeat", "9")])
        self.assertEqual(flagged(2, 1, 15), [])                                # always paid twice a month
        self.assertEqual(flagged(2, 1, 15, 20), [("repeat", "20")])
        self.assertEqual(flagged(1, 1, 9, months=("08", "09")), [])            # October's came late
        self.assertEqual(flagged(1, 1, 9, 20, months=("08", "09")), [("repeat", "20")])
        self.assertEqual(flagged(0, 1, 9), [])                                 # nothing old to compare with
        self.assertEqual(flagged(1, 1, 9, amount=-1425), [])                   # paid in two parts
        self.assertEqual(flagged(1, 1, 9, expected_amount=0), [])
        self.assertEqual(flagged(1, 1, 9, except_months=[11]), [])

    def test_quarterly_payment_not_due_is_not_missing(self):
        f = fact(kind="expected_payment", match_text="USATAXPYMT", cadence="quarterly", due_months=[1, 4, 6, 9])
        self.assertEqual(checker.check_month([f], [], [], "2026-11"), [])
        self.assertEqual(len(checker.check_month([f], [], [], "2026-09")), 1)

    def test_seasonal_amount_is_not_flagged(self):
        f = fact(kind="usual_amount", match_text="KING MILLING", expected_amount=450, tolerance_pct=25,
                 except_months=[11, 12])
        self.assertEqual(checker.check_month([f], [line("a", "KING MILLING CO", -910, "Cost of goods sold")], [], "2026-11"), [])
        self.assertEqual(len(checker.check_month([f], [line("a", "KING MILLING CO", -910, "Cost of goods sold", d="2026-10-05")], [], "2026-10")), 1)

    def test_business_share(self):
        f = fact(kind="business_share", match_text="VERIZON", business_pct=50)
        self.assertEqual(len(checker.check_month([f], [line("a", "VERIZON WIRELESS", -170, "Phone and internet")], [], "2026-11")), 1)
        self.assertEqual(checker.check_month([f], [line("a", "VERIZON WIRELESS", -170, "Phone and internet", pct=50)], [], "2026-11"), [])

    def test_new_payee_check_ignores_known_payees(self):
        f = fact(kind="new_payee_check", account="Contractors", min_amount=600)
        history = [{"description": "ZELLE TO LUIS GARCIA", "date": "2026-10-01", "amount": -1300, "account": "Contractors"}]
        lines = [line("a", "ZELLE TO LUIS GARCIA", -1250, "Contractors"),
                 line("b", "ZELLE TO J&R TREE SERVICE", -2400, "Contractors"),
                 line("c", "ZELLE TO NEW KID", -100, "Contractors")]
        self.assertEqual([x["line"] for x in checker.check_month([f], lines, history, "2026-11")], ["b"])


class ReaderTests(unittest.TestCase):
    def test_verify_finds_quotes_and_rejects_invented_ones(self):
        files = {"emails.txt": ["Subject: x", "That's my brother. He lent us $33,000 in 2023."]}
        ok = reader.verify({"evidence": [{"file": "emails.txt", "line": 2, "quote": "He lent us $33,000"}]}, files)
        near = reader.verify({"evidence": [{"file": "emails.txt", "line": 1, "quote": "my brother"}]}, files)
        bad = reader.verify({"evidence": [{"file": "emails.txt", "line": 2, "quote": "he lent us $30,000"}]}, files)
        self.assertTrue(ok[0]["found"])
        self.assertTrue(near[0]["found"])
        self.assertEqual(near[0]["found_line"], 2)
        self.assertFalse(bad[0]["found"])

    def test_unverified_fact_raises_no_flags(self):
        client = reader.load_client("ortiz")
        reading = {"facts": [{**fact(match_text="SYSCO CREDIT", account="Cost of goods sold"), "summary": "x",
                              "confidence": 1, "evidence": [{"file": "emails.txt", "line": 3, "quote": "words that are not there"}]}]}
        facts = reader.memory_for("ortiz", reading, client)
        self.assertFalse(facts[0]["verified"])
        s = evaluate.score({"ortiz": reading})
        ortiz = next(c for c in s["clients"] if c["client"] == "ortiz")
        self.assertFalse(any(p["caught"] for p in ortiz["problems"]))

    def test_backtest_counts_past_bookings(self):
        client = reader.load_client("ortiz")
        bt = reader.backtest(fact(match_text="KEVIN ORTIZ", account="Loan payable"), client["history"])
        self.assertEqual(bt["matched"], 20)
        self.assertEqual(bt["same_account"], 20)

    def test_offline_read_uses_cache_and_never_calls(self):
        res = reader.read_client("bella", offline=True)
        self.assertTrue(res["cached"])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(reader.AIUnavailable):
                reader.read_client("bella", offline=True, cache_dir=Path(tmp))

    def test_changed_files_invalidate_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            fd = Path(tmp) / "firm"
            shutil.copytree(ROOT / "firm", fd)
            (fd / "bella" / "emails.txt").write_text((fd / "bella" / "emails.txt").read_text() + "\nP.S.\n")
            with self.assertRaises(reader.AIUnavailable):
                reader.read_client("bella", offline=True, firm_dir=fd)

    def test_schema_has_no_nullable_fields(self):
        schema = json.dumps(reader._schema(["emails.txt"]))
        self.assertNotIn("null", schema)


class EndToEndTests(unittest.TestCase):
    def test_oracle_memory_is_perfect(self):
        t = evaluate.score(evaluate.oracle_readings())["totals"]
        self.assertEqual(t["caught"], t["problems"])
        self.assertEqual(t["false_flags"], 0)

    def test_saved_readings_score(self):
        t = evaluate.score(reader.read_all(offline=True))["totals"]
        self.assertEqual(t["verified"], t["claude_facts"])
        self.assertGreaterEqual(t["caught"], 20)
        self.assertEqual(t["false_flags"], 0)
        self.assertGreaterEqual(t["found"], 25)

    def test_client_view_shape(self):
        v = pipeline.client_view("rivera")
        self.assertIsNone(v["error"])
        self.assertTrue(v["facts"] and v["flags"])
        ids = {f["id"] for f in v["facts"]}
        self.assertTrue(all(fl["fact"] in ids for fl in v["flags"]))



# ------------------------------------------------------------------ the handover agent (no API calls)

from ownermemory import agent, packet  # noqa: E402

NO_MSG = {"to": "", "channel": "none", "send_on": "", "text": ""}


def agent_fact(**kw):
    base = dict(summary="s", kind="booking_rule", evidence=[], match_text="", direction="either", account="",
                active_until="", cadence="none", due_months=[], expected_amount=0, tolerance_pct=0,
                except_months=[], business_pct=0, min_amount=0, confidence=0.9, replaces="")
    return {**base, **kw}


class PacketTest(unittest.TestCase):
    def test_every_ledger_row_reads_back_from_the_pdf(self):
        for c in reader.firm()["clients"]:
            parsed = packet.read_packet(packet.make_packet(c["id"]).read_bytes())
            hist = reader.load_client(c["id"])["history"]
            self.assertEqual(parsed["client_id"], c["id"])
            self.assertEqual(len(parsed["ledger"]), len(hist), c["id"])
            for a, b in zip(parsed["ledger"], hist):
                self.assertEqual((a["date"], a["description"], round(a["amount"], 2), a["account"], a["memo"]),
                                 (b["date"], b["description"], round(b["amount"], 2), b["account"], b.get("memo") or ""))


class HandoverToolsTest(unittest.TestCase):
    def setUp(self):
        self.h = agent.Handover(packet.make_packet("bella").read_bytes())

    def test_quote_must_be_on_the_page(self):
        good = self.h.save_fact(**agent_fact(match_text="CARD 4417", account="Owner draw",
                                       evidence=[{"page": 2, "quote": "4417 is my personal card"}]))
        bad = self.h.save_fact(**agent_fact(match_text="CARD 4417", account="Owner draw",
                                      evidence=[{"page": 2, "quote": "4417 is the salon's business card"}]))
        self.assertTrue(good["usable"])
        self.assertFalse(bad["usable"])
        self.assertEqual(good["old_ledger"]["same_account"], good["old_ledger"]["matched"])

    def test_fix_must_follow_the_owners_rule_and_finish_needs_everything(self):
        self.h.save_fact(**agent_fact(match_text="CARD 4417", account="Owner draw",
                                evidence=[{"page": 2, "quote": "4417 is my personal card"}]))
        self.assertIn("error", self.h.finish("too early"))
        self.h.review_sources()
        self.assertIn("error", self.h.finish("not checked"))
        probs = self.h.check_month()["problems"]
        self.assertEqual([p["line"] for p in probs], ["bella-013"])
        self.assertIn("error", self.h.resolve(probs[0]["id"], "fix_booking", "Supplies", 0, "r", NO_MSG))
        self.assertIn("error", self.h.finish("problem open"))
        self.assertIn("settled", self.h.resolve(probs[0]["id"], "fix_booking", "Owner draw", 0, "owner's rule", NO_MSG))
        self.assertTrue(self.h.finish("done")["finished"])

    def test_fact_saved_after_the_check_must_be_checked_before_finishing(self):
        self.h.check_month()
        self.h.review_sources()
        self.h.save_fact(**agent_fact(match_text="CARD 4417", account="Owner draw",
                                evidence=[{"page": 2, "quote": "4417 is my personal card"}]))
        self.assertIn("check_month", self.h.finish("one fact was never checked")["error"])
        self.assertEqual([p["line"] for p in self.h.check_month()["problems"]], ["bella-013"])

    def test_fact_that_cannot_change_the_check_does_not_force_another(self):
        self.h.check_month()
        self.h.review_sources()
        quote = [{"page": 2, "quote": "4417 is my personal card"}]
        self.h.save_fact(**agent_fact(kind="working_with_client", evidence=quote))
        self.h.save_fact(**agent_fact(match_text="CARD 4417", account="Owner draw",
                                evidence=[{"page": 2, "quote": "words that are not there"}]))
        self.assertTrue(self.h.finish("done")["finished"])

    def test_dropping_or_replacing_a_fact_drops_its_problems(self):
        card = agent_fact(match_text="CARD 4417", account="Owner draw",
                          evidence=[{"page": 2, "quote": "4417 is my personal card"}])
        first = self.h.save_fact(**card)["id"]
        old = self.h.check_month()["problems"][0]["id"]
        second = self.h.save_fact(**{**card, "replaces": first})["id"]
        self.assertIn("error", self.h.resolve(old, "fix_booking", "Owner draw", 0, "r", NO_MSG))
        new = self.h.check_month()["problems"][0]["id"]
        self.assertIn("settled", self.h.resolve(new, "fix_booking", "Owner draw", 0, "r", NO_MSG))
        self.h.delete_fact(second, "wrong")
        state = self.h.snapshot()
        self.assertEqual((state["problems"], state["resolutions"]), ([], []))
        self.h.review_sources()
        self.assertIn("error", self.h.finish("not rechecked"))
        self.assertEqual(self.h.check_month()["problems"], [])
        self.assertTrue(self.h.finish("done")["finished"])

    def test_missing_payment_needs_a_question_not_a_fix(self):
        self.h.save_fact(**agent_fact(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly",
                                evidence=[{"page": 2, "quote": "Rent goes to $2,850 starting January"}]))
        p = self.h.check_month()["problems"][0]
        self.assertEqual(p["type"], "missing")
        self.assertIn("error", self.h.resolve(p["id"], "fix_booking", "Rent", 0, "r", NO_MSG))
        self.assertIn("error", self.h.resolve(p["id"], "ask_client", "", 0, "r", NO_MSG))
        msg = {"to": "Gina", "channel": "phone call", "send_on": "Monday", "text": "Was rent paid?"}
        self.assertIn("settled", self.h.resolve(p["id"], "ask_client", "", 0, "only she knows", msg))

    def test_short_rent_needs_a_question_not_a_fix(self):
        self.h.month = [line("bella-x", "CHECK 1201 PINE PLAZA LLC", -2700, "Rent")]
        self.h.save_fact(**agent_fact(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly", expected_amount=2850,
                                evidence=[{"page": 2, "quote": "Rent goes to $2,850 starting January"}]))
        p = self.h.check_month()["problems"][0]
        self.assertEqual((p["type"], p["line"]), ("amount", "bella-x"))
        self.assertIn("$2,700.00 this month", p["text"])
        self.assertIn("error", self.h.resolve(p["id"], "fix_booking", "Rent", 0, "r", NO_MSG))

    def test_rent_paid_twice_is_found_with_the_ledger_from_the_pdf(self):
        self.h.month = [line("bella-x", "CHECK 1201 PINE PLAZA LLC", -2850, "Rent"),
                        line("bella-y", "CHECK 1209 PINE PLAZA LLC", -2850, "Rent", d="2026-11-20")]
        self.h.save_fact(**agent_fact(kind="expected_payment", match_text="PINE PLAZA", cadence="monthly", expected_amount=2850,
                                evidence=[{"page": 2, "quote": "Rent goes to $2,850 starting January"}]))
        p, = self.h.check_month()["problems"]
        self.assertEqual((p["type"], p["line"]), ("repeat", "bella-y"))
        self.assertIn("error", self.h.resolve(p["id"], "fix_booking", "Rent", 0, "r", NO_MSG))

    def test_review_sources_lists_email_and_return_lines(self):
        lines = self.h.review_sources()["lines"]
        self.assertTrue(any("Verizon" in x["line"] for x in lines))
        self.assertFalse(any(x["line"].startswith("From:") for x in lines))


class AgentRunsTest(unittest.TestCase):
    def test_saved_runs_score(self):
        runs = evaluate.load_runs()
        self.assertEqual(len(runs), 8)
        t = evaluate.score_agent(runs)["totals"]
        self.assertEqual((t["found"], t["caught"], t["settled"], t["false_flags"], t["finished"]), (26, 21, 21, 0, 8))


if __name__ == "__main__":
    unittest.main()
