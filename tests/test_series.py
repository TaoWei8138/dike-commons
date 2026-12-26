"""独立校验采购最优性、连续捐赠、申领、库存与资金守恒、合成报告。"""

import itertools
import unittest
from collections import Counter

from pydantic import ValidationError

from dike import Commons, Council, Intake, Kit, Need, Rulebook, Rules, advance
from dike.allocation import feasible_edges
from dike.demo import demo_seats, sample_batch
from dike.incentives import minimum_contract
from dike.market import procure, select
from dike.rounds import Balance
from dike.scenarios import SCENARIOS, SITES, ExtraGift, RunConfig, calendar
from dike.series import Process, compare_series, run_series


class PurchaseTests(unittest.TestCase):
    def test_all_three_by_three_procurement_graphs(self):
        people, kits = list("ABC"), list("xyz")
        price = dict(zip(kits, [0, 11, 29]))
        rules = Rules(proof_loss_pct=2)
        reserves = [0] + [minimum_contract(rules, n).reserve for n in range(1, 4)]
        for mask in range(512):
            costs = {
                h: {k: price[k] for j, k in enumerate(kits) if (mask >> (3 * i + j)) & 1}
                for i, h in enumerate(people)
            }
            options = []
            for assignments in itertools.product([None] + kits, repeat=3):
                chosen = [k for k in assignments if k]
                if len(chosen) != len(set(chosen)) or any(
                    k and k not in costs[h] for h, k in zip(people, assignments)
                ):
                    continue
                n = len(chosen)
                fee = sum(price[k] for k in chosen)
                options.append((n, tuple(bool(k) for k in assignments), -fee, fee + reserves[n]))
            for cash in (0, 28, 55, 73, 96, 125, 150):
                wish = max(v for v in options if v[3] <= cash)
                selection = select(people, costs, rules, 0, cash)
                outlay = sum(price[k] for k in selection.buy)
                actual = (
                    len(selection.households),
                    tuple(h in selection.households for h in people),
                    -outlay,
                    outlay + (selection.terms.reserve if selection.terms else 0),
                )
                self.assertEqual(actual, wish, (mask, cash))
                shortfall = min([o[3] - cash for o in options if o[0] == wish[0] + 1], default=None)
                self.assertEqual(selection.extra_for_next, shortfall)

    def test_priority_can_buy_over_cheaper_option_only_after_count_is_maximized(self):
        options = {"A": {"x": 60}, "B": {"y": 0}, "C": {"z": 0}}
        p = select(list(options), options, Rules(), 0, 100)
        self.assertEqual(p.households, ("B", "C"))
        self.assertEqual(p.buy, ())
        # With one existing unit the two lower-priority people cannot both be served.
        options["C"] = {"y": 0}
        p = select(list(options), options, Rules(), 0, 100)
        self.assertEqual(p.households, ("A",))
        self.assertEqual(p.buy, ("x",))

    def test_cash_carry_and_procurement_cost_charged_once(self):
        before = Commons(council=Council(seats=demo_seats()))
        first, _ = advance(before, Intake(period=1, grant=100), None)
        item = Kit(id="paid", category="Food", site=SITES["Central"], through=3, purchase_price=70)
        second, _ = advance(first, Intake(period=2, arrivals=(item,)), None)
        self.assertEqual((second.balance.purchases, second.balance.available), (70, 30))
        third, _ = advance(second, Intake(period=3), None)
        self.assertEqual(third.balance.available, 30)
        fourth, _ = advance(third, Intake(period=4), None)
        self.assertEqual(fourth.balance.expired, 1)
        self.assertEqual(fourth.balance.available, 30)
        with self.assertRaises(ValueError):
            advance(before, Intake(period=1, grant=69, arrivals=(item,)), None)
        with self.assertRaises(ValueError):
            advance(second, Intake(period=3, grant=100, arrivals=(item,)), None)

    def test_market_never_charges_gifts_or_buys_an_ineligible_kit(self):
        rules = Rules()
        batch = sample_batch(1, kits=1, grant=300)
        people = [f"H{i}" for i in range(1, 9)]
        gift = batch.arrivals[0]
        other = gift.model_copy(update={"id": "other", "category": "Water", "purchase_price": 5})
        for bad in (gift, other.model_copy(update={"through": 0}), other.model_copy(update={"id": gift.id})):
            with self.assertRaises(ValueError):
                procure(Balance(), batch, (bad,), rules, people, Rulebook())
        bought, plan = procure(Balance(), batch, (other,), rules, people, Rulebook())
        self.assertEqual(bought.arrivals, batch.arrivals)
        self.assertFalse(plan.buy)
        self.assertEqual(len(plan.households), 1)

    def test_only_verified_alternatives_in_range_can_be_matched(self):
        need = Need(
            category="Food",
            alternatives=("Clothing",),
            critical=False,
            poverty_score=0.2,
            site=SITES["Riverside"],
        )
        kits = [
            Kit(id="a", category="Food", through=1, site=SITES["North Ridge"]),
            Kit(id="b", category="Clothing", through=1, site=SITES["Central"]),
            Kit(id="c", category="Water", through=1, site=SITES["Riverside"]),
        ]
        self.assertEqual(set(feasible_edges({"h": need}, {k.id: k for k in kits}, 20000)["h"]), {"b"})
        with self.assertRaises(ValidationError):
            Need(
                category="Food",
                alternatives=("Food",),
                critical=False,
                poverty_score=0.2,
                site=SITES["Central"],
            )


class SeriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples = {s: run_series(RunConfig(scenario=s)) for s in SCENARIOS}

    def test_daily_and_cumulative_ledgers(self):
        for key, r in self.samples.items():
            cash = stock = unmet = active = 0
            issued = set()
            for t, d in enumerate(r["days"], 1):
                self.assertEqual((d["day"], d["opening_cash"], d["opening_stock"]), (t, cash, stock))
                incoming = sum(g["cash"] for g in d["donations"])
                self.assertEqual(incoming, d["cash"])
                self.assertEqual(sum(g["quantity"] for g in d["donations"]), d["goods"])
                self.assertEqual(sum(r["kits"][i]["price"] for i in d["purchases"]), d["purchase_cost"])
                self.assertEqual(d["reserve"], d["fees"] + d["audit_spend"] + d["released"])
                cash += incoming - d["purchase_cost"] - d["fees"] - d["audit_spend"]
                stock += d["goods"] + len(d["purchases"]) - d["issued"] - len(d["expired"])
                active += len(d["new_cases"]) - len(d["completed"])
                unmet += d["new_units"] - d["received"]
                self.assertEqual(
                    (cash, stock, active, unmet),
                    (d["closing_cash"], sum(d["stock"].values()), d["pending"], sum(d["remaining"].values())),
                )
                self.assertGreaterEqual(min(cash, stock, active, unmet), 0)
                people = set()
                for p in d["households"]:
                    self.assertNotIn(p["household"], people)
                    people.add(p["household"])
                    if not p["kit"]:
                        continue
                    self.assertNotIn(p["kit"], issued)
                    issued.add(p["kit"])
                    item = r["kits"][p["kit"]]
                    self.assertLessEqual(item["day"], t)
                    self.assertLessEqual(t, item["through"])
                    self.assertEqual(
                        (item["end"], item["household"], item["case"]), (t, p["household"], p["case"])
                    )
                    self.assertIn(item["category"], p["acceptable"])
                    self.assertEqual(item["status"], "received" if p["delivered"] else "lost")
            s = r["summary"]
            self.assertEqual(len(issued), s["issued"])
            self.assertEqual(
                (cash, stock, active, unmet), (s["balance"], s["stock"], s["pending"], s["unmet"])
            )
            self.assertEqual(s["received"] + s["lost"], s["issued"])
            self.assertEqual(s["goods"] + s["bought"], s["issued"] + s["stock"] + s["expired"])
            self.assertEqual(s["requested"], sum(len(c["items"]) for c in r["cases"].values()))
            for c in r["cases"].values():
                self.assertEqual(
                    Counter(c["items"]),
                    Counter(c["remaining"]) + Counter(x["category"] for x in c["received"]),
                )
                self.assertEqual(bool(c["remaining"]), c["closed"] is None)

    def test_seed_and_prefix_stability(self):
        cfg = RunConfig(scenario="flood", days=10)
        self.assertEqual(run_series(cfg)["days"], self.samples["flood"]["days"][:10])
        self.assertEqual(
            list(calendar(cfg)),
            list(calendar(cfg.model_copy(update={"policy": Rulebook(), "flexible": True}))),
        )
        self.assertNotEqual(list(calendar(cfg)), list(calendar(cfg.model_copy(update={"seed": 8}))))
        for d, e in zip(calendar(cfg), calendar(cfg.model_copy(update={"cash_pct": 0}))):
            self.assertEqual((d.cases, d.goods, d.offers), (e.cases, e.goods, e.offers))
            self.assertEqual(e.cash, 0)

    def test_finished_case_and_unmet_report(self):
        report = self.samples["flood"]
        case = report["cases"]["C001"]
        self.assertEqual(case["items"], ["Food"] * 3)
        self.assertEqual([k["day"] for k in case["received"]], [1, 3, 7])
        self.assertEqual(case["closed"], 7)
        self.assertEqual([v["effective"] for v in report["versions"]], [1, 6, 11])
        self.assertEqual(report["summary"]["received"], 148)
        self.assertEqual(report["summary"]["unmet"], 57)
        self.assertEqual(report["summary"]["completed"], 52)

    def test_interruption_carries_inventory_and_pauses_review_without_evidence(self):
        gap = self.samples["gap"]
        self.assertTrue(all(d["cash"] == 0 for d in gap["days"][6:14]))
        self.assertTrue(all(d["issued"] == 0 for d in gap["days"][7:14]))
        self.assertGreater(gap["days"][14]["issued"], 0)
        self.assertTrue(any(e["outcome"] == "no_evidence" for e in gap["events"]))
        self.assertEqual(len(gap["versions"]), 2)
        window = gap["days"][7:14]
        expired = sum(len(d["expired"]) for d in window)
        self.assertEqual(expired, 34)
        self.assertEqual(
            expired,
            window[0]["opening_stock"] + sum(d["goods"] for d in window) - sum(window[-1]["stock"].values()),
        )

    def test_day_eight_donations_leave_the_past_unchanged(self):
        original = self.samples["gap"]
        for kind, amount, outcome in (("Cash", 500, (118, 50, 40)), ("Food", 10, (107, 40, 54))):
            gift = ExtraGift(day=8, category=kind, amount=amount)
            report = run_series(RunConfig(scenario="gap", extras=(gift,)))
            self.assertEqual(report["days"][:7], original["days"][:7])
            self.assertEqual(report["days"][7]["donations"][-1]["id"], "EX08-1")
            for old, changed in zip(original["days"], report["days"]):
                self.assertEqual(old["new_cases"], changed["new_cases"])
                self.assertEqual(old["prices"], changed["prices"])
                self.assertEqual(
                    old["donations"], [d for d in changed["donations"] if not d["id"].startswith("EX")]
                )
            self.assertEqual(
                tuple(report["summary"][key] for key in ("received", "completed", "expired")), outcome
            )
            if kind == "Food":
                items = [item for item in report["kits"].values() if item["source"] == "EX08-1"]
                self.assertEqual(len(items), 10)
                self.assertTrue(all(k["status"] == "expired" and k["end"] == 11 for k in items))

    def test_first_dispatch_needs_exact_reserve_despite_stock(self):
        day = self.samples["gap"]["days"][7]
        self.assertEqual((day["opening_cash"], day["extra_for_next"]), (8, 20))
        self.assertGreater(sum(day["stock"].values()), 0)
        for added, issued in ((19, 0), (20, 1)):
            gift = ExtraGift(day=8, category="Cash", amount=added)
            changed = run_series(RunConfig(scenario="gap", days=8, extras=(gift,)))["days"][7]
            self.assertEqual(changed["issued"], issued)
            self.assertEqual(changed["reserve"], 28 * issued)
            self.assertEqual(changed["purchase_cost"], 0)

    def test_long_custom_policy_charges_only_actual_purchases(self):
        gifts = tuple(ExtraGift(day=t, category="Clothing", amount=14) for t in range(1, 91, 5))
        cfg = RunConfig(
            scenario="winter",
            seed=2147483647,
            days=90,
            flexible=True,
            goods_pct=200,
            allow_buy=False,
            extras=gifts,
            policy=Rulebook(audit_floor=100),
        )
        r = run_series(cfg)
        s = r["summary"]
        self.assertGreater(s["cases"], s["families"])
        self.assertEqual(s["bought"], 0)
        self.assertEqual(s["issued"], s["audits"])
        self.assertGreater(s["issued"], 0)
        self.assertTrue(
            all(row["issued"] == row["audits"] and row["purchase_cost"] == 0 for row in r["days"])
        )

    def test_multiple_manual_donations_are_unscaled_and_reversible(self):
        cfg = RunConfig(
            scenario="community",
            days=8,
            cash_pct=0,
            goods_pct=0,
            extras=(
                ExtraGift(day=3, category="Cash", amount=200),
                ExtraGift(day=3, category="Food", amount=4),
                ExtraGift(day=3, category="Water", amount=5),
                ExtraGift(day=4, category="Cash", amount=35),
            ),
        )
        report = run_series(cfg)
        self.assertEqual(report["summary"]["cash"], 235)
        self.assertEqual(report["summary"]["goods"], 9)
        self.assertEqual([d["id"] for d in report["days"][2]["donations"]], ["EX03-1", "EX03-2", "EX03-3"])
        self.assertFalse(report["days"][1]["issued"])
        self.assertTrue(report["days"][2]["issued"])
        comparison = compare_series(cfg, report)
        reverted = next(r for r in comparison if r["changes"] == {"extras": []})
        self.assertEqual(reverted["summary"], run_series(cfg.model_copy(update={"extras": ()}))["summary"])

    def test_manual_gifts_validate_time_quantity_and_capacity(self):
        for day, kind, amount in (
            (0, "Cash", 10),
            (9, "Food", 4),
            (4, "Cash", 0),
            (1, "Water", 15),
            (2, "Gold", 4),
            (1, "Cash", 100_001),
            (1, "Food", 1.5),
        ):
            with self.assertRaises(ValidationError):
                RunConfig(days=8, extras=[dict(day=day, category=kind, amount=amount)])
        bulk = ExtraGift(day=1, category="Medicine", amount=14)
        with self.assertRaises(ValidationError):
            RunConfig(extras=(bulk, ExtraGift(day=5, category="Water", amount=1)))
        with self.assertRaises(ValidationError):
            RunConfig(extras=(ExtraGift(day=1, category="Cash", amount=2),) * 91)
        gifts = tuple(ExtraGift(day=t, category="Clothing", amount=14) for t in range(1, 91, 5))
        high = run_series(RunConfig(scenario="winter", days=90, goods_pct=200, cash_pct=0, extras=gifts))
        self.assertEqual(high["summary"]["issued"], 0)
        self.assertEqual(high["summary"]["stock"] + high["summary"]["expired"], high["summary"]["goods"])
        self.assertTrue(all(sum(d["stock"].values()) <= 84 for d in high["days"]))

    def test_default_comparisons_include_giving_options(self):
        group = compare_series(RunConfig(scenario="gap"), self.samples["gap"])
        valued = next(
            row
            for row in group
            if row["changes"] == {"extras": [{"day": 8, "category": "Cash", "amount": 330}]}
        )
        self.assertEqual(valued["summary"]["completed"], 48)
        for category, closed in (("Cash", 50), ("Food", 40)):
            entry = next(
                row for row in group if row["changes"].get("extras", [{}])[0].get("category") == category
            )
            self.assertEqual(entry["summary"]["completed"], closed)

    def test_cash_only_goods_only_and_zero_funding(self):
        for goods, cash, buy in ((0, 100, True), (0, 100, False), (200, 0, True), (0, 0, True)):
            r = run_series(RunConfig(days=8, goods_pct=goods, cash_pct=cash, allow_buy=buy))
            s = r["summary"]
            self.assertEqual(s["goods"] == 0, not goods)
            self.assertEqual(s["bought"] > 0, cash > 0 and buy)
            if cash == 0 or not buy:
                self.assertEqual(s["issued"], 0)
                self.assertEqual(s["cash"], s["balance"])
            else:
                self.assertGreater(s["issued"], 0)

    def test_flexible_scenario_uses_same_need_lists_and_no_extra_claim(self):
        cfg = RunConfig(scenario="winter")
        old = self.samples["winter"]
        changed = run_series(cfg.model_copy(update={"flexible": True}))
        for i, e in old["cases"].items():
            c = changed["cases"][i]
            self.assertEqual(c["items"], e["items"])
            self.assertEqual(
                Counter(c["items"]), Counter(c["remaining"]) + Counter(x["category"] for x in c["received"])
            )
        self.assertEqual((old["summary"]["received"], changed["summary"]["received"]), (108, 118))
        self.assertEqual((old["summary"]["completed"], changed["summary"]["completed"]), (37, 30))
        self.assertEqual([d["donations"] for d in old["days"]], [d["donations"] for d in changed["days"]])

    def test_lost_pack_keeps_case_open_and_triggers_next_day_review(self):
        for r in self.samples.values():
            for a, b in zip(r["days"], r["days"][1:]):
                self.assertEqual(a["lost"], b["review"]["undelivered"])
                self.assertEqual(a["lost"], b["review"]["restored"])
                for h in a["households"]:
                    if h["kit"] and not h["delivered"]:
                        self.assertNotIn(h["case"], a["completed"])
                        next_h = next(x for x in b["households"] if h["household"] == x["household"])
                        self.assertEqual(next_h["waiting"], h["waiting"] + 1)

    def test_fixed_rule_and_rejected_inputs(self):
        r = run_series(RunConfig(days=15, policy=Rulebook()))
        self.assertEqual(len(r["versions"]), 1)
        self.assertFalse(r["events"])
        for extra in [
            {"days": 91},
            {"days": False},
            {"cash_pct": -1},
            {"goods_pct": 201},
            {"seed": -1},
            {"scenario": "unknown"},
            {"policy": {"recipient": "C001"}},
            {"households": ["h"]},
        ]:
            with self.assertRaises(ValidationError):
                RunConfig(**extra)
        with self.assertRaises(ValueError):
            Process(RunConfig()).step(list(calendar(RunConfig(days=2)))[1])

    def test_comparisons_are_reproducible(self):
        cfg = RunConfig(days=3)
        options = compare_series(cfg)
        self.assertEqual(options, compare_series(cfg, run_series(cfg)))
        self.assertEqual(options[-1]["changes"], {"policy": Rulebook().model_dump()})
