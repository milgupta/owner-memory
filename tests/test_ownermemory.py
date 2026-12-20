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


if __name__ == "__main__":
    unittest.main()
