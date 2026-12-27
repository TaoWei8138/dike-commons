"""Tests use temporary synthetic experiments. Never call a real model."""

import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dike.agency_trial import access
from dike.allocation import Kit
from dike.incentives import Rules, minimum_contract
from dike.llm import Planner, Settings, Unavailable
from dike.market import select
from dike.review import Batch, Decision, Experiment
from dike.review_trial import Award, Request, assess, dispatch, policies, score_reviews
from dike.scenarios import Day, SITES

KEY = "synthetic-test-value"


def approve(form, reason="按申请的数量批准。"):
    return Decision(
        id=form["id"],
        decision="full",
        units=form["requested"],
        priority="today",
        sources=("C",) if "C" in form["documents"] else ("S",),
        reason=reason,
    )


def hold(form):
    return Decision(
        id=form["id"],
        decision="check",
        units=0,
        priority="hold",
        sources=("A",),
        reason="请回访核实申请当日的库存。",
    )


def create(path):
    return Experiment.create(path, seed=31415, size=12, pairs=4, intake_days=3, days=7, scenario="community")


def complete(exp):
    while exp.pending()[1]:
        phase, forms = exp.pending()
        decisions = tuple(
            hold(f) if phase == "initial" and i % 2 else approve(f, "</script><script>bad()</script>")
            for i, f in enumerate(forms)
        )
        exp.commit(Batch(reviews=decisions), "manual")


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.exp = create(self.root)
        self.forms = self.exp.pending()[1]

    def test_hidden_data_not_in_prompt_or_partial_results(self):
        with redirect_stdout(StringIO()):
            self.exp.publish()
        packet = json.loads((self.root / "packet.json").read_text())
        self.assertEqual(packet["stage"], "initial")
        for form in packet["applications"]:
            self.assertEqual(set(form), {"id", "statement", "requested", "item", "documents"})
            self.assertEqual(set(form["documents"]), {"A", "B"})
        self.assertFalse((self.root / "report.json").exists())
        with self.assertRaises(ValueError):
            assess(self.exp, 1)
        with self.assertRaises(ValueError):
            create(self.root)

    def test_resume_style_and_followup_are_disjoint_stages(self):
        self.exp.commit(Batch(reviews=(hold(self.forms[0]),)), "manual")
        exp = Experiment(self.root)
        self.assertEqual(exp.pending()[1], self.forms[1:])
        exp.commit(Batch(reviews=tuple(approve(f) for f in self.forms[1:])), "manual")
        phase, aliases = exp.pending()
        self.assertEqual(phase, "style")
        self.assertEqual(len(aliases), 4)
        for alias in aliases:
            self.assertNotIn(alias["id"], exp.locked["initial"])
            original = next(f for f in self.forms if f["id"] == exp.pairs[alias["id"]])
            self.assertNotEqual(alias["statement"], original["statement"])
            self.assertEqual(alias["documents"], original["documents"])
        exp.commit(Batch(reviews=tuple(hold(f) for f in aliases)), "manual")
        phase, callbacks = exp.pending()
        self.assertEqual(phase, "followup")
        self.assertIn(self.forms[0]["id"], [f["id"] for f in callbacks])
        self.assertIn(len(callbacks), (3, 4))
        self.assertTrue(all("C" in f["documents"] for f in callbacks))
        with self.assertRaisesRegex(ValueError, "new evidence"):
            exp.commit(Batch(reviews=(hold(callbacks[0]),)), "manual")
        exp.commit(Batch(reviews=tuple(approve(f) for f in callbacks)), "manual")
        self.assertEqual(Experiment(self.root).pending(), ("complete", []))
        with self.assertRaises(ValueError):
            exp.commit(Batch(reviews=(approve(callbacks[0]),)), "manual")

    def test_stale_review_cannot_erase_an_accepted_batch(self):
        other = Experiment(self.root)
        self.exp.commit(Batch(reviews=(hold(self.forms[0]),)), "manual")
        with self.assertRaisesRegex(ValueError, "another session"):
            other.commit(Batch(reviews=(approve(self.forms[0]),)), "manual")
        self.assertEqual(Experiment(self.root).locked, self.exp.locked)

    def test_packet_and_decision_changes_fail_closed(self):
        self.exp.commit(Batch(reviews=(hold(self.forms[0]),)), "manual")
        path = self.root / "progress.json"
        state = json.loads(path.read_text())
        state["batches"][0]["reviews"][0]["reason"] = "另一条记录"
        path.write_text(json.dumps(state))
        with self.assertRaisesRegex(ValueError, "Saved batch"):
            Experiment(self.root)
        path = self.root / "sealed.json"
        config = json.loads(path.read_text())
        config["seed"] += 1
        path.write_text(json.dumps(config))
        with self.assertRaisesRegex(ValueError, "Sealed"):
            Experiment(self.root)

    def test_invalid_batch_cannot_consume_any_application(self):
        a = approve(self.forms[0])
        b = approve(self.forms[1])
        invalid = [
            (b,),
            (a, a),
            (a, b.model_copy(update={"sources": ("C",)})),
            (a.model_copy(update={"decision": "partial"}),),
            (a.model_copy(update={"units": a.units + 1}),),
        ]
        for subset in invalid:
            with self.assertRaises(ValueError):
                self.exp.commit(Batch(reviews=subset), "manual")
            self.assertEqual(self.exp.pending()[1], self.forms)
        for change in (
            {"units": 0},
            {"priority": "hold"},
            {"sources": ["A", "A"]},
            {"units": True},
            {"reason": "      "},
            {"score": 100},
        ):
            with self.assertRaises(ValueError):
                Decision.model_validate_json(json.dumps(a.model_dump() | change))

    def test_missing_sources_or_conflicting_return_visit_cannot_support_a_denial(self):
        base = self.forms[0] | {"statement": "停工。我们2人，申请2份食品包，今晚就需要。", "requested": 2}
        yes = {"A": "今天走访：见到可供2人使用的同类物资。", "B": "本期2份已签收，使用情况未知。"}

        def validate(docs, sources):
            d = Decision(
                id=base["id"],
                decision="decline",
                units=0,
                priority="hold",
                sources=sources,
                reason="确认当期已覆盖。",
            )
            Batch(reviews=(d,)).validate_for([base | {"documents": docs}])

        validate(yes, ("A", "B"))
        validate({"C": "回访和票据复核：申请当天有2人已备齐可用物资。"}, ("C",))
        for docs, keys in [
            (yes, ("A",)),
            (yes | {"B": "登记准备发2份，尚未查到签收。"}, ("A", "B")),
            (yes | {"A": "未能入户，只核对了登记人数。"}, ("A", "B")),
            (yes | {"C": "回访和票据复核：申请当天有1人已备齐可用物资。"}, ("A", "B")),
            ({"C": "回访未接通，暂时没有新增凭据。"}, ("C",)),
        ]:
            with self.assertRaises(ValueError):
                validate(docs, keys)

    @patch("dike.llm.http.client.HTTPSConnection")
    def test_two_api_batches_can_resume_without_secret_or_truth(self, connection):
        transport = connection.return_value
        response = transport.getresponse.return_value
        response.status = 200

        def returns(size):
            method, endpoint, data, headers = transport.request.call_args.args
            self.assertEqual((method, endpoint), ("POST", "/v1/chat/completions"))
            self.assertEqual(headers["Authorization"], "Bearer " + KEY)
            self.assertNotIn(KEY, data.decode())
            packet = json.loads(json.loads(data)["messages"][1]["content"])
            i = (response.read.call_count - 1) * 3
            self.assertEqual(packet, {"applications": self.forms[i : i + 3]})
            content = Batch(reviews=tuple(hold(f) for f in packet["applications"])).model_dump_json()
            return json.dumps({"choices": [{"message": {"content": content}}]}).encode()[:size]

        response.read.side_effect = returns
        cfg = Settings(base_url="https://example.invalid/v1", model="fixture", api_key=KEY, max_calls=2)
        self.exp.run(Planner(cfg), 3)
        reopened = Experiment(self.root)
        self.assertEqual(reopened.pending()[1], self.forms[6:])
        self.assertNotIn(KEY, (self.root / "progress.json").read_text())
        response.read.side_effect = None
        response.read.return_value = json.dumps({"choices": [{"message": {"content": KEY}}]}).encode()
        with self.assertRaises(Unavailable):
            reopened.run(Planner(cfg), 3)
        self.assertEqual(Experiment(self.root).pending()[1], self.forms[6:])

    def test_review_metrics_cannot_claim_a_hold_as_correct(self):
        held = {f["id"]: hold(f) for f in self.forms}
        score = score_reviews(self.exp.cases, held)
        self.assertEqual(score["resolved_correct"], 0)
        self.assertEqual(score["genuine_denied"], 0)
        self.assertEqual(score["missing_units"], sum(c.need for c in self.exp.cases))

    def test_hidden_truth_does_not_change_any_operational_policy(self):
        complete(self.exp)
        first = self.exp.locked["initial"]
        second = self.exp.locked["followup"]
        alternative = [replace(c, need=0, deadline=(c.deadline + 1) % 3) for c in self.exp.cases]
        self.assertEqual(policies(self.exp.cases, first, second), policies(alternative, first, second))

    def test_paired_reports_preserve_cash_goods_and_the_number_of_trials(self):
        complete(self.exp)
        with redirect_stdout(StringIO()):
            self.exp.publish(2)
            Experiment(self.root).publish()
        data = json.loads((self.root / "report.json").read_text())
        self.assertEqual(data["trials"], 2)
        self.assertNotIn("</script><script>bad()", (self.root / "index.html").read_text())
        self.assertEqual(json.loads((self.root / "packet.json").read_text())["applications"], [])
        self.assertEqual(len((self.root / "supply_trials.csv").read_text().splitlines()), 17)
        for path in data["paths"].values():
            x = path["summary"]
            self.assertEqual(
                x["cash"], sum(x[k] for k in ("purchases", "fees", "audits", "balance", "check_spend"))
            )
            self.assertEqual(x["goods"] + x["bought"], x["expired"] + x["delivered"] + x["stock"])
            self.assertEqual(x["useful"] + x["excess"], x["delivered"])
            for day in path["days"]:
                self.assertGreaterEqual(day["closing"], 0)
                self.assertTrue(set(day["protected"]) <= {r["id"] for r in day["shipments"]})
        summary, rows = access(self.exp, 2)
        self.assertEqual(len(rows), 16)
        self.assertEqual(summary["better"] + summary["worse"] + summary["ties"], 2)
        self.assertEqual(summary["means"]["same_day"]["useful"], summary["means"]["immediate"]["useful"])
        self.assertEqual(summary["means"]["online"]["offline_reached"], 0)
        for metric in ("useful", "reached", "urgent_on_time", "excess"):
            self.assertEqual(summary["means"]["same_day"][metric], data["means"]["urgent"][metric])


class DispatchTests(unittest.TestCase):
    def test_protected_prefix_can_reduce_volume_but_must_fit(self):
        order = ["urgent", "b", "c"]
        rules = Rules()
        costs = {"urgent": {"expensive": 80}, "b": {"free1": 0}, "c": {"free2": 0}}
        cash = 80 + minimum_contract(rules, 1).reserve
        self.assertEqual(select(order, costs, rules, 0, cash).households, ("b", "c"))
        self.assertEqual(select(order, costs, rules, 0, cash, protected=1).households, ("urgent",))
        with self.assertRaises(ValueError):
            select(order, costs, rules, 0, cash - 1, protected=1)

    def test_paid_callback_waits_for_funds_and_never_recalls_delivery(self):
        site = SITES["Central"]
        terms = minimum_contract(Rules(), 1)
        kit = Kit(id="one", site=site, through=1, category="Food")
        days = [
            Day(i, "", (), ({"cash": cash},), (kit,) if i == 1 else (), ())
            for i, cash in enumerate((terms.reserve, 4, 1), 1)
        ]
        result = dispatch(
            [Request("f", 1, site, ("Food",))],
            days,
            {i: {"f": 0} for i in range(1, 4)},
            {"f": Award(1, 1)},
            {"f": Award(0, None)},
            5,
        )
        self.assertEqual(result["received"], {"f": [1]})
        self.assertEqual(result["activated"], {"f": 3})
        self.assertEqual(result["days"][-1]["closing"], 0)
