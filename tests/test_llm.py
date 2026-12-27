"""Exercise model plans with deterministic provider responses. Never use live credentials."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dike import Priorities, Rulebook
from dike.export import export_llm
from dike.llm import Planner, Settings
from dike.scenarios import RunConfig
from dike.series import run_series

FAKE_KEY = "test-only-private-value"
URGENT = Rulebook(priorities=Priorities(urgency=100, lottery=0))


def make_planner(limit=1):
    return Planner(
        Settings(base_url="https://example.invalid/v1", model="test", api_key=FAKE_KEY, max_calls=limit)
    )


def response(orders, reason="Keep urgent deliveries and serve the longer wait."):
    return json.dumps(
        {"orders": [{"household": h, "kit": i} for h, i in orders.items()], "explanation": reason}
    )


class ModelTests(unittest.TestCase):
    def setUp(self):
        mock = patch("dike.llm.http.client.HTTPSConnection")
        self.connection = mock.start().return_value
        self.addCleanup(mock.stop)
        self.reply = self.connection.getresponse.return_value
        self.reply.status = 200
        self.reply.read.side_effect = self.answer
        self.responses = []
        self.output = response

    def answer(self, size):
        method, path, body, headers = self.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer " + FAKE_KEY)
        self.assertNotIn(FAKE_KEY, body.decode())
        payload = json.loads(json.loads(body)["messages"][1]["content"])
        self.responses.append(payload)
        value = self.output(dict(payload["reference"]))
        return json.dumps({"choices": [{"message": {"content": value}}]}).encode()[:size]

    def test_equal_score_replacement_changes_the_actual_recipient(self):
        def prefer_waiting(orders):
            orders["H056"] = orders.pop("H072")
            return response(orders)

        self.output = prefer_waiting
        cfg = RunConfig(days=3, policy=URGENT)
        report = run_series(cfg, planner=make_planner())
        self.assertEqual([d["day"] for d in self.responses], [2])
        self.assertEqual(report["llm"]["replaced"], 1)
        day = report["days"][1]
        kit = day["allocation"]["reference"]["H072"]
        self.assertEqual(report["kits"][kit]["household"], "H056")
        self.assertEqual(report["days"][2]["allocation"]["reason"], "call_limit")
        self.assertNotIn("site", json.dumps(self.responses))
        self.assertNotIn("donor", json.dumps(self.responses))

    def test_selected_quote_is_purchased_and_funded(self):
        def buy_water(orders):
            orders["H053"] = "P02W1"
            return response(orders)

        self.output = buy_water
        report = run_series(RunConfig(days=2), planner=make_planner())
        day = report["days"][1]
        self.assertEqual(day["purchases"], ["P02W1"])
        self.assertEqual(day["purchase_cost"], 16)
        self.assertEqual(day["closing_cash"], day["cash"] - 16 - day["fees"] - day["audit_spend"])

    def test_rejected_plans_revert_the_entire_day(self):
        def modified(orders):
            if reason == "dispatch_count":
                orders.pop("H043")
            elif reason == "duplicate_assignment":
                orders["H043"] = orders["H054"]
            elif reason == "ineligible_match":
                orders["H043"] = "D01G03-1"
            elif reason == "urgent_coverage":
                orders["H056"] = orders.pop("H038")
            elif reason == "priority_gap":
                orders["H056"] = orders.pop("H072")
            elif reason == "purchase_budget":
                orders["H043"] = "P02F1"
            return response(orders)

        self.output = modified
        cfg = RunConfig(days=2)
        baseline = run_series(cfg)
        for reason in (
            "dispatch_count",
            "duplicate_assignment",
            "ineligible_match",
            "urgent_coverage",
            "priority_gap",
            "purchase_budget",
        ):
            with self.subTest(reason):
                actual = run_series(cfg, planner=make_planner())
                self.assertEqual(actual["days"][1]["allocation"]["reason"], reason)
                self.assertEqual(actual["kits"], baseline["kits"])
                self.assertEqual(actual["summary"], baseline["summary"])

    def test_bounded_gap(self):
        def swap(orders):
            orders["H056"] = orders.pop("H072")
            return response(orders)

        self.output = swap
        for gap, expected in [(33, 0), (34, 1)]:
            actual = run_series(RunConfig(days=2), planner=make_planner(), max_score_gap=gap)
            self.assertEqual(actual["llm"]["replaced"], expected)

    def test_preserve_governance_and_cap_requests(self):
        cfg = RunConfig(days=12)
        result = run_series(cfg, planner=make_planner(12))
        reference = run_series(cfg)
        for field in ("events", "versions", "summary", "kits"):
            self.assertEqual(result[field], reference[field])
        self.assertIn("governance_review", result["llm"]["days_by_reason"])
        self.assertEqual(result["llm"]["accepted"], len(self.responses))
        self.assertEqual(len(self.responses), len(set(p["day"] for p in self.responses)))

    def test_provider_failure_pauses_requests_and_hides_errors(self):
        for status in (302, 401, 429, 500):
            self.reply.status = status
            self.connection.request.reset_mock()
            result = run_series(RunConfig(days=4, policy=URGENT), planner=make_planner(4))
            self.assertEqual(self.connection.request.call_count, 1)
            self.assertEqual(result["days"][1]["allocation"]["reason"], f"http_{status}")
            self.assertEqual(result["days"][2]["allocation"]["reason"], "provider_paused")
            self.assertNotIn(FAKE_KEY, json.dumps(result))
        self.connection.request.side_effect = TimeoutError(FAKE_KEY)
        result = run_series(RunConfig(days=2), planner=make_planner())
        self.assertEqual(result["days"][1]["allocation"]["reason"], "connection_failed")
        self.assertNotIn(FAKE_KEY, json.dumps(result))

    def test_export_is_offline_and_does_not_include_settings(self):
        self.output = lambda orders: response(orders, "</script><script>alert(1)</script>")
        with TemporaryDirectory() as folder:
            out = Path(folder)
            page, report = export_llm(RunConfig(days=2), make_planner(), 0, out)
            self.assertEqual(report["llm"]["accepted"], 1)
            self.assertNotIn("<script>alert(1)", page.read_text())
            for item in out.iterdir():
                self.assertNotIn(FAKE_KEY, item.read_text())
                self.assertNotIn("example.invalid", item.read_text())
            with self.assertRaises(FileExistsError):
                export_llm(RunConfig(days=2), make_planner(), 0, out)
            self.assertEqual(self.connection.request.call_count, 1)

    def test_malformed_or_secret_echo_is_not_saved(self):
        for value in ("bad JSON", "{}", '{"orders": [], "explanation": "empty"}', FAKE_KEY):
            self.output = lambda orders: value
            result = run_series(RunConfig(days=2), planner=make_planner())
            self.assertEqual(result["days"][1]["allocation"]["reason"], "invalid_response")
            self.assertNotIn(FAKE_KEY, json.dumps(result))

    def test_private_configuration(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            config = f'model="fixture"\napi_key="{FAKE_KEY}"\nbase_url="https://example.invalid/v1"'
            file.write_text(config)
            self.assertNotIn(FAKE_KEY, repr(Planner.load(file).settings))
            for invalid in [
                config.replace("https:", "http:"),
                config + "\nunknown=true",
                config + "\ninvalid",
            ]:
                file.write_text(invalid)
                with self.assertRaises(ValueError) as err:
                    Planner.load(file)
                self.assertNotIn(FAKE_KEY, str(err.exception))
