"""Bounded monthly reviews, cash-backed commitments and matched donation trials."""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dike import ContinuityPolicy, Council, Draft, Priorities, Rulebook
from dike.continuity import (
    Grant,
    Inflow,
    Record,
    Sponsor,
    Sponsors,
    dispatch,
    funding,
    outages,
    paired,
    plan_months,
    prepaid,
    reconsider,
    score,
    screen,
    strategies,
    top_up,
    validate_transfer,
)
from dike.council import Comparison, Measure
from dike.llm import Planner, Settings, Unavailable
from dike.participation import Environment, detection, incentive, learn
from dike.reconnect import Visit, compare_visits, reconnect
from dike.renewal import Decisions, RenewalBook, Resolution
from dike.support import study


def decision(form, **override):
    units, months = form["requested"], form["consent_months"]
    kind = "fund" if units else "pause"
    if form["unreachable"] and units:
        if form["previous_units"]:
            kind, units, months = "bridge", 1, 1
        else:
            kind, units = "check", 0
    return Resolution(
        **(
            dict(
                id=form["id"],
                kind=kind,
                units=units,
                months=months if units else 0,
                urgent=False,
                reason="Synthetic review fixture",
            )
            | override
        )
    )


def review(packet):
    return Decisions(reviews=tuple(decision(f) for f in packet["applications"]))


def completed(path, seed=111):
    book = RenewalBook.create(path, seed)
    while p := book.packet():
        book.commit(review(p), "manual")
    return book


def parcel(h="A", n=1, end=2, urgent=False):
    return Grant(h, "N111", n, end, urgent, "fund")


def flow(month, cash=0, gifts=0, project=0, pledge=0, paid=0, donors=(), standby=()):
    return Inflow(month, pledge, paid, cash, gifts, donors, standby, project)


def packet(*grants, withdrawn=()):
    return {g.household: g for g in grants}, dict.fromkeys(withdrawn, "withdrawn"), []


class MonthlyReview(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.book = RenewalBook.create(self.root / "book", 73)

    def test_only_current_evidence_is_published_and_a_complete_decision_set_is_required(self):
        p = self.book.publish()
        self.assertEqual(p["month"], 1)
        self.assertEqual(set(p), {"month", "applications"})
        for form in p["applications"]:
            self.assertEqual(
                set(form),
                {
                    "id",
                    "household",
                    "requested",
                    "consent_months",
                    "previous_units",
                    "unreachable",
                    "S",
                    "A",
                    "B",
                },
            )
        accepted = review(p)
        for batch in (accepted.reviews[1:], (accepted.reviews[0],) * len(accepted.reviews)):
            with self.assertRaises(ValueError):
                self.book.commit(Decisions(reviews=batch), "manual")
        self.assertEqual(self.book.packet(), p)
        stale = RenewalBook(self.book.path)
        self.book.commit(accepted, "manual")
        with self.assertRaisesRegex(ValueError, "Reload"):
            stale.commit(accepted, "manual")
        self.assertEqual(RenewalBook(self.book.path).packet()["month"], 2)
        with self.assertRaises(ValueError):
            RenewalBook.create(self.book.path, 73)
        with self.assertRaises(ValueError):
            study(self.book, Rulebook(), 5, 1, self.root / "out")

    def test_commitment_checks_on_scenario_packet_and_answer(self):
        self.book.commit(review(self.book.packet()), "manual")
        file = self.book.path / "decisions.json"
        for key in ("packet", "hash", "response"):
            original = json.loads(file.read_text())
            changed = json.loads(file.read_text())
            if key == "response":
                changed["rounds"][0][key]["reviews"][0]["reason"] = "edited"
            else:
                changed["rounds"][0][key] = "edited"
            file.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                RenewalBook(self.book.path)
            file.write_text(json.dumps(original))
        (self.book.path / "scenario.json").write_text('{"seed": 234}')
        with self.assertRaisesRegex(ValueError, "Scenario"):
            RenewalBook(self.book.path)

    def test_consent_evidence_and_offline_bridge(self):
        f = self.book.packet()["applications"][0] | dict(
            requested=2, consent_months=2, A="每月还缺0份", B="本期无法核实"
        )
        pause = dict(kind="pause", units=0, months=0)
        for invalid in (
            dict(units=3),
            dict(months=3),
            dict(kind="bridge"),
            dict(reason="     "),
            pause,
            pause | dict(kind="check", urgent=True),
        ):
            with self.assertRaises(ValueError):
                decision(f, **invalid).validate_for(f)
        decision(f, **pause).validate_for(f | {"B": f["A"]})
        withdrawn = f | {"requested": 0}
        with self.assertRaises(ValueError):
            decision(withdrawn, kind="check").validate_for(withdrawn)
        decision(withdrawn).validate_for(withdrawn)
        lost = f | dict(unreachable=True, previous_units=2)
        bridge = decision(lost)
        self.assertEqual((bridge.kind, bridge.units, bridge.months), ("bridge", 1, 1))
        bridge.validate_for(lost)
        with self.assertRaises(ValueError):
            bridge.validate_for(lost | dict(previous_units=0))
        with self.assertRaises(ValueError):
            decision(f).validate_for(lost)

    @patch("dike.llm.http.client.HTTPSConnection")
    def test_api_sees_one_packet_and_can_resume_without_sending_truth(self, conn):
        settings = Settings(
            base_url="https://example.invalid/v1", model="fixture", api_key="synthetic-fixture-key"
        )
        response = conn.return_value.getresponse.return_value
        response.status = 200
        for month in (1, 2):
            p = self.book.packet()
            self.assertEqual(p["month"], month)
            content = review(p).model_dump_json()
            response.read.return_value = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            planner = Planner(settings)
            self.book.run(planner)
            self.assertEqual(planner.calls, 1)
            body = json.loads(conn.return_value.request.call_args.args[2])
            self.assertEqual(json.loads(body["messages"][1]["content"]), p)
            self.assertNotIn("fixture-key", json.dumps(body))
            self.book = RenewalBook(self.book.path)
            self.assertNotIn("fixture-key", json.dumps(self.book.state))
            self.assertEqual(self.book.state["rounds"][-1]["source"], "api")
        response.status = 500
        before = self.book.packet()
        with self.assertRaises(Unavailable):
            self.book.run(Planner(settings))
        self.assertEqual(self.book.packet(), before)

    def test_recheck_requires_positive_independent_agreement_fresh_consent_and_contact(self):
        p = self.book.packet()
        self.book.commit(review(p), "manual")
        p = self.book.packet()
        form = p["applications"][0]
        self.assertEqual((p["month"], form["consent_months"]), (2, 3))
        self.book.commit(
            Decisions(reviews=(decision(form, kind="check", months=0, units=0), *review(p).reviews[1:])),
            "manual",
        )
        while batch := self.book.packet():
            self.book.commit(review(batch), "manual")
        rule = ContinuityPolicy()
        records = reconsider(self.book, 7)
        for note, expected in (
            (Record(True, 1, 1), True),
            (Record(True, 1, None), False),
            (Record(False, 1, 1), False),
            (Record(True, 0, 0), False),
            (Record(True, 1, 2), False),
        ):
            schedule = plan_months(
                self.book, rule, 7, strategies(rule)["chosen"], records | {form["id"]: note}
            )
            self.assertEqual(form["household"] in schedule[2][0], expected)
            if expected:
                grant = schedule[2][0][form["household"]]
                self.assertEqual((grant.kind, grant.units, grant.until), ("recheck", 1, 3))
            self.assertNotIn(form["household"], schedule[3][0])
            for active, status, _ in schedule:
                self.assertFalse(any(h in active for h, reason in status.items() if reason == "withdrawn"))


class MonthlyLedger(unittest.TestCase):
    def setUp(self):
        self.fixed = strategies(ContinuityPolicy(reserve_pct=100))["chosen"]
        self.single = packet(parcel(n=2))
        self.empty = packet()

    def test_only_spendable_cash_backs_a_commitment_and_no_one_goes_without_first(self):
        plan = [self.single, self.single]
        rows = dispatch(plan, [flow(1, 2), flow(2)], self.fixed, 5)
        self.assertEqual(rows[0]["given"], {"A": 1})
        self.assertEqual(rows[0]["backing"], [("A", 2)])
        self.assertEqual(rows[1]["due"], ["A"])
        self.assertEqual(rows[1]["given"], {"A": 1})
        self.assertEqual(rows[1]["closing"], 0)
        for receipt in (flow(1, gifts=3, pledge=6), flow(1, 1, pledge=8)):
            ledger = dispatch(plan, [receipt, flow(2)], self.fixed, 5)
            self.assertEqual(ledger[0]["backing"], [])
            self.assertEqual(ledger[1]["given"], {"A": 0})
        active = packet(parcel(n=2), parcel("B", n=2))
        for amount in (1, 2):
            ledger = dispatch([active, active], [flow(1, amount), flow(2)], self.fixed, 5)
            self.assertEqual(ledger[0]["committed"], [])
            self.assertLessEqual(max(ledger[0]["given"].values()), 1)

    def test_beneficiary_can_withdraw_but_promised_aid_cannot_disappear(self):
        receipts = [flow(1, 2), flow(2)]
        result = dispatch([self.single, packet(parcel("B"), withdrawn=["A"])], receipts, self.fixed, 1)
        self.assertEqual(result[1]["released"], [("A", 2)])
        self.assertEqual(result[1]["given"], {"B": 1})
        with self.assertRaises(ArithmeticError):
            dispatch([self.single, self.empty], receipts, self.fixed, 1)
        with self.assertRaises(ValueError):
            dispatch([self.single], [flow(1, pledge=0, paid=1)], self.fixed, 1)
        with self.assertRaises(ValueError):
            dispatch([self.single], receipts, self.fixed, 1)

    def test_entry_slots_and_multiple_months_keep_earned_commitments(self):
        s = replace(self.fixed, entry_pct=100, horizon=2)
        new = parcel("N", end=3, urgent=True)
        a = parcel(end=3)
        result = dispatch(
            [packet(a), packet(a, new), packet(a, new)], [flow(1, 3), flow(2, 1), flow(3)], s, 14
        )
        self.assertEqual(result[0]["committed"], [("A", 2), ("A", 3)])
        self.assertEqual(result[1]["entry"], ["N"])
        self.assertEqual(result[1]["given"], {"A": 1, "N": 1})
        self.assertEqual(result[2]["given"], {"A": 1, "N": 0})
        self.assertEqual(result[2]["locked_after"], 0)
        no_lock = dispatch([packet(a), packet(a, new)], [flow(1, 1), flow(2, 1)], s, 14)
        self.assertEqual(no_lock[1]["given"], {"A": 0, "N": 1})

    def test_replacements_stop_before_original_donor_is_debited_and_expire(self):
        s = Sponsors()

        def settle(t, paid=False, standby=(), active=True):
            f = flow(t, donors=(Sponsor("D", "A", paid),), standby=standby)
            return s.settle(f, {"A": parcel(end=9)} if active else {}, True, {"A": 0})

        self.assertEqual(settle(1, standby=("B",))["replacements"], {"A": "B"})
        self.assertEqual(settle(2, paid=True), dict(paid={"A": "D"}, missed={}, replacements={}))
        self.assertEqual(settle(3, standby=("C",))["replacements"], {"A": "C"})
        self.assertEqual(settle(4)["replacements"], {"A": "C"})
        self.assertFalse(settle(5)["replacements"])
        self.assertTrue(settle(6, standby=("E",))["replacements"])
        self.assertFalse(settle(7, active=False)["replacements"])
        self.assertFalse(settle(8, paid=True, active=False)["paid"])
        self.assertFalse(settle(9)["replacements"])

    def test_redirected_or_duplicated_donations_cannot_increase_aid(self):
        retry = Sponsor("D", "A", False)
        direct = Sponsor("D", "A", True)
        current = [packet(parcel("A"), parcel("B"))]
        for donors in ((retry, direct), (direct, Sponsor("D", "B", True))):
            with self.assertRaises((ArithmeticError, ValueError)):
                dispatch(current, [flow(1, donors=donors)], self.fixed, 2)
        result = dispatch([packet(parcel("B"))], [flow(1, donors=(direct,))], self.fixed, 2)
        self.assertEqual(result[0]["given"], {"B": 0})
        self.assertEqual(result[0]["closing"], 0)

    def test_sponsor_coverage_can_satisfy_a_backed_first_but_does_not_pay_twice(self):
        plan = [packet(parcel()), packet(parcel())]
        receipts = [flow(1, 2), flow(2, donors=(Sponsor("D", "A", True),))]
        result = dispatch(plan, receipts, self.fixed, 4)
        self.assertEqual(result[1]["due"], ["A"])
        self.assertEqual(result[1]["given"], {"A": 1})
        self.assertEqual(result[1]["free"], 1)

    def test_only_earlier_receipts_can_cover_an_observed_project_shortfall(self):
        mode = replace(self.fixed, project_buffer=True, horizon=0)
        regular = [flow(1, project=1, pledge=4, paid=2), flow(2, project=1, pledge=4), flow(3, project=1)]
        advance = prepaid(regular)
        self.assertEqual(sum(f.project for f in regular), sum(f.project for f in advance))
        schedule = [packet(*(parcel(str(j), end=3) for j in range(4)))] * 3
        ledger = dispatch(schedule, advance, mode, 3)
        self.assertEqual([r["project_release"] for r in ledger], [1, 2, 0])
        self.assertEqual(ledger[0]["project_locked"], 2)
        self.assertEqual(ledger[2]["closing"], 0)
        with self.assertRaises(ValueError):
            prepaid([flow(1)])

    def test_ring_fenced_top_ups_never_replace_baseline_awards_or_create_promises(self):
        grants = packet(parcel(n=2), parcel("N", urgent=True))
        s = replace(self.fixed, horizon=0, entry_pct=100)
        base = dispatch([grants, grants], [flow(1, 1), flow(2)], s, 5)
        proposed = dispatch([grants, grants], [flow(1, 3), flow(2, 3)], s, 5)
        for deposit in (0, 1, 3, 9):
            rows, cost, balance = top_up(base, proposed, deposit, 5)
            self.assertEqual(cost, 5)
            self.assertEqual(balance, max(0, deposit - cost))
            self.assertEqual(sum(r["rider"]["spent"] for r in rows), deposit - balance)
            for before, after in zip(base, rows, strict=True):
                self.assertEqual(after["committed"], before["committed"])
                self.assertEqual(after["free"] + after["rider"]["remaining"], after["closing"])
                self.assertTrue(all(q <= after["given"][h] for h, q in before["given"].items()))
        self.assertEqual(base[0]["given"], {"A": 0, "N": 1})
        with self.assertRaises(ValueError):
            top_up(base, proposed, -1)
        with self.assertRaises(ValueError):
            top_up(base, [dict(proposed[0], plans={}), proposed[1]], 2)

    def test_first_unit_reserve_uses_only_present_or_past_conditions(self):
        schedule = [packet(parcel(n=2)), packet(parcel(n=2), parcel("B"), parcel("N", urgent=True))]
        for pledged, expected in ((2, {"A": 1, "B": 1, "N": 1}), (0, {"A": 1, "B": 0, "N": 1})):
            # No new flexible resources on the second date, vary interruption status only.
            base = dispatch(schedule, [flow(1, 1), flow(2, pledge=pledged)], self.fixed, 8)
            paths, _, _ = top_up(base, None, 3, 8)
            self.assertEqual(paths[0]["given"], {"A": 1})
            self.assertEqual(paths[1]["given"], expected)
            self.assertEqual(top_up(base, None, 1, 8)[0][1]["given"], {"A": 0, "B": 0, "N": 1})
            alternative = ContinuityPolicy(reserve_priority="continuity", reserve_open_pct=0)
            self.assertEqual(top_up(base, None, 1, 8, alternative)[0][1]["given"], {"A": 1, "B": 0, "N": 0})
            self.assertEqual(top_up(base, None, 3, 8, alternative)[0][1]["given"], {"A": 1, "B": 0, "N": 1})

    def test_pause_protects_order_once_without_creating_a_promise_or_delivery(self):
        a = parcel(end=4)
        schedule = [packet(a), packet(withdrawn=["A"]), packet(a), packet(a)]
        payments = [flow(1, 1), flow(2), flow(3), flow(4)]
        rule = ContinuityPolicy(pause_priority="reserve", return_periods=1)
        original = dispatch(schedule, payments, strategies(rule)["chosen"], 7)
        plain = top_up(original, None, 1, 7)[0]
        held = top_up(original, None, 1, 7, rule)[0]
        self.assertEqual(held[1]["rider"]["remaining"], 1)
        self.assertEqual(held[1]["given"], {})
        self.assertEqual(held[1]["backing"], [])
        self.assertEqual(held[2]["rider"]["retained"], ["A"])
        self.assertEqual(held[2]["given"]["A"], 1)
        self.assertEqual(held[3]["rider"]["retained"], [])
        self.assertEqual(plain[2]["given"]["A"], 0)
        for plan in (
            [packet(a), self.empty, packet(a), packet(a)],
            [packet(a), packet(withdrawn=["A"]), self.empty, packet(a)],
            [self.empty, packet(withdrawn=["A"]), packet(a), packet(a)],
        ):
            mode = strategies(ContinuityPolicy(pause_priority="both", return_periods=1))["chosen"]
            rows = dispatch(plan, [flow(1, 1 if plan[0][0] else 0), *payments[1:]], mode, 7)
            self.assertTrue(all(not r["retained"] for r in rows))
            self.assertTrue(all(not r["rider"]["retained"] for r in top_up(rows, None, 1, 7, rule)[0]))
        with self.assertRaises(ValueError):
            dispatch([packet(a, withdrawn=["A"])], [flow(1, 1)], self.fixed, 7)

    def test_pause_priority_cannot_take_a_new_emergency_slot(self):
        mode = strategies(ContinuityPolicy(pause_priority="both", urgent_entry_pct=100))["chosen"]
        a = parcel(end=3)
        plan = [packet(a), packet(withdrawn=["A"]), packet(a, parcel("B", end=3, urgent=True))]
        ledger = dispatch(plan, [flow(1, 1), flow(2), flow(3, 1)], mode, 2)
        self.assertEqual(ledger[-1]["retained"], ["A"])
        self.assertEqual(ledger[-1]["given"], {"A": 0, "B": 1})


class StudyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.b = completed(self.root / "first")
        self.rule = ContinuityPolicy()

    def test_paired_accounts_are_exact_and_no_promised_payment_is_lost(self):
        result, rows = paired(self.b, self.rule, 202, 4)
        self.assertEqual(len(rows), len(strategies(self.rule)) * 2 * 4)
        for r in rows:
            self.assertEqual(r["issued"], r["honored"] + r["withdrawn"])
            self.assertEqual(
                r["shipped"] + r["expired"] + r["last_month_cash"],
                r["cash_in"] + r["direct"] + r["handoffs"] + r["gifts"],
            )
            self.assertEqual(r["need_months"], r["paid_months"] + r["review_gap"] + r["fund_gap"])
            self.assertLessEqual(r["kept_pairs"], r["eligible_pairs"])
        for weather, modes in result["examples"].items():

            def pay(k):
                return [r["pay"] for r in modes[k]]

            self.assertEqual(pay("chosen"), pay("equal"))
            self.assertEqual(pay("chosen"), pay("advance"))
            for mode, rows in modes.items():
                for row in rows:
                    self.assertEqual(
                        row["closing"], row["free"] + row["locked_after"] + row["project_locked"]
                    )
                    if weather == "gap" and row["month"] in (6, 7):
                        self.assertEqual(row["public_paid"], 0)
                        self.assertFalse(row["pay"]["paid"])
                self.assertEqual(
                    score(self.b, rows)["eligible_pairs"], result["means"][weather][mode]["eligible_pairs"]
                )
        with self.assertRaises(ValueError):
            paired(self.b, self.rule, 10, 0)

    def test_hidden_outcomes_do_not_enter_dispatch_and_future_receipts_do_not_change_history(self):
        chosen = strategies(self.rule)["chosen"]
        observed = reconsider(self.b, 7)
        schedule = plan_months(self.b, self.rule, 7, chosen, observed)
        money = funding(self.b, 7, False)
        self.b.events = [replace(e, need=3 - e.need, urgent=not e.urgent) for e in self.b.events]
        self.assertEqual(schedule, plan_months(self.b, self.rule, 7, chosen, observed))
        self.assertEqual(money, funding(self.b, 7, False))
        new_money = [*money[:-1], replace(money[-1], one_time=99)]
        main = dispatch(schedule, money, chosen, 7)
        late = dispatch(schedule, new_money, chosen, 7)
        self.assertEqual(main[:-1], late[:-1])
        self.assertEqual(top_up(main, None, 6, 7)[0][:-1], top_up(late, None, 6, 7)[0][:-1])

    def test_candidate_screen_is_paired_and_new_cohort_preserves_actual_grants(self):
        second = completed(self.root / "second", 112)
        choices, rows = screen(self.b, self.rule, 120, 2)
        self.assertEqual(len(choices["options"]), 60)
        self.assertEqual(len(rows), 2 * 2 * 60)
        self.assertEqual({r["seed"] for r in rows}, {120, 121, 10120, 10121})
        self.assertIn(choices["personal"], choices["eligible"])
        self.assertGreaterEqual(
            choices["fit"][choices["personal"]]["issued"], choices["fit"]["current"]["issued"]
        )
        v, events = validate_transfer(second, self.rule, choices, 20120, 3)
        for weather, example in v["sample"].items():
            self.assertEqual(len(example["current"]), 12)
            for k in ["first6", "extra0", "extra3", "extra6", "extra12"]:
                for base, live in zip(example["current"], example[k], strict=True):
                    self.assertEqual(base["pay"], live["pay"])
                    self.assertEqual(base["backing"], live["backing"])
                    self.assertEqual(
                        live["closing"],
                        live["locked_after"]
                        + live["project_locked"]
                        + live["free"]
                        + live["rider"]["remaining"],
                    )
                    self.assertTrue(
                        all(
                            q <= live["given"][h] <= live["plans"][h]["units"]
                            for h, q in base["given"].items()
                        )
                    )
            m = v["comparison"][weather]["metrics"]
            for key in ["kept_pairs", "useful", "issued", "fully_met"]:
                self.assertEqual(m["current"][key], m["extra0"][key])
            self.assertEqual(m["first6"]["cash_in"], m["free6"]["cash_in"])
            self.assertEqual(m["extra6"]["cash_in"], m["free6"]["cash_in"])
        self.assertTrue(all(r["reductions"] == 0 for r in events if r["mode"].startswith(("extra", "first"))))

    def test_outage_sweep_includes_project_default_and_all_start_dates(self):
        result, rows = outages(self.b, self.rule, 456, 2)
        self.assertEqual(len(result["options"]), 15)
        self.assertEqual(len(rows), 2 * 11 * 20)
        self.assertEqual({r["start"] for r in rows}, set(range(1, 12)))
        for start in result["by_start"]:
            self.assertEqual(start["free6"]["cash_in"], start["first6"]["cash_in"])
            self.assertEqual(start["first6"]["cash_in"] - start["current"]["cash_in"], 6)
            self.assertGreaterEqual(start["first6"]["kept_pairs"], start["current"]["kept_pairs"])
            self.assertEqual(start["first6"]["reductions"], 0)
        for ledger in result["sample"].values():
            self.assertEqual(sum(r["project_in"] for r in ledger), 10)
            for r in ledger[5:7]:
                self.assertEqual(r["public_paid"] + r["project_in"] + len(r["pay"]["paid"]), 0)

    def test_outreach_needs_fresh_consent_and_matching_new_sources(self):
        book = RenewalBook.create(self.root / "visitor", 74)
        p = book.packet()
        form = p["applications"][0]
        check = decision(form, kind="check", units=0, months=0)
        book.commit(Decisions(reviews=(check, *review(p).reviews[1:])), "manual")
        while p := book.packet():
            book.commit(review(p), "manual")
        mode = strategies(self.rule)["chosen"]
        schedule = plan_months(book, self.rule, 9, mode, reconsider(book, 9))
        payments = funding(book, 9, True)
        original = dispatch(schedule, payments, mode, 9)
        h = form["household"]
        yes = Visit(True, True, 1, 1)
        withdrawn = next(e for e in book.events if e.requested == 0)
        with self.assertRaises(ValueError):
            reconnect(book, original, {withdrawn.id: yes})
        for note in (
            Visit(False, True, 1, 1),
            Visit(True, False, 1, 1),
            Visit(True, True, 0, 1),
            Visit(True, True, None, 1),
            Visit(True, True, 4, 4),
        ):
            unconfirmed = reconnect(book, original, {check.id: note})
            self.assertNotIn(h, unconfirmed[0]["plans"])
        confirmed = reconnect(book, original, {check.id: yes})
        self.assertNotIn(h, original[0]["given"])
        self.assertEqual(confirmed[0]["plans"][h]["until"], 1)
        self.assertEqual(confirmed[1:], original[1:])
        self.assertEqual(top_up(confirmed, None, 0)[0][0]["given"][h], 0)
        live = top_up(confirmed, None, 6)[0]
        self.assertEqual(live[0]["given"][h], 1)
        self.assertEqual(live[0]["pay"], original[0]["pay"])
        self.assertEqual(score(book, live)["cash_in"], score(book, original)["cash_in"] + 6)
        totals, rows = compare_visits([book], self.rule, 15, 2)
        self.assertEqual(len(rows), 8)
        self.assertEqual(totals["means"]["closed"]["displaced"], 0)
        self.assertEqual(totals["means"]["closed"]["attempts"], 0)
        self.assertEqual(totals["means"]["visit"]["attempts"], 1)

    def test_report_can_run_without_optional_cohorts(self):
        out = self.root / "one"
        study(self.b, Rulebook(), 23, 1, out)
        self.assertNotIn("validation", json.loads((out / "report.json").read_text()))
        self.assertNotIn("@@DATA@@", (out / "index.html").read_text())
        for dest, other, last in (
            (out, None, None),
            (self.root / "other", self.b, None),
            (self.root / "other", None, self.b),
        ):
            with self.assertRaises(ValueError):
                study(self.b, Rulebook(), 23, 1, dest, other, last)

    def test_full_study_is_replayable_and_escapes_evidence_before_embedding(self):
        other = completed(self.root / "second", 112)
        last = completed(self.root / "third", 113)
        case = last.events[0]
        last.accepted[case.id] = last.accepted[case.id].model_copy(
            update={"reason": "</script><script>fake</script>"}
        )
        out = self.root / "report"
        study(self.b, Rulebook(), 123, 1, out, other, last)
        self.assertEqual(
            {f.name for f in out.iterdir()},
            {
                "index.html",
                "report.json",
                "learning.csv",
                "paths.csv",
                "candidates.csv",
                "validation.csv",
                "outages.csv",
                "visits.csv",
                "english.html",
            },
        )
        text = (out / "index.html").read_text()
        english = (out / "english.html").read_text()
        self.assertNotIn("@@STYLE@@", english)
        self.assertNotIn("@@DATA@@", english)
        self.assertNotIn("<script>fake", english)
        self.assertNotIn("<script>fake", text)
        self.assertIn("fake", text)
        self.assertNotIn("https://", text)
        d = json.loads((out / "report.json").read_text())
        self.assertEqual(d["outages"]["scenario"], last.state["scenario"])
        self.assertEqual(d["validation"]["scenario"], other.state["scenario"])
        self.assertEqual(d["comparison"]["fit_seed"], 123)
        self.assertEqual(d["comparison"]["test_seed"], 10123)
        self.assertEqual(d["validation"]["seed"], 20123)
        self.assertEqual(d["outages"]["seed"], 30123)


class RepeatedChoices(unittest.TestCase):
    def test_honesty_margin_is_small_and_can_change_sign(self):
        rule = ContinuityPolicy()
        env = Environment()
        self.assertAlmostEqual(detection(rule, env), 0.64)
        self.assertAlmostEqual(incentive(rule, env, 0.55), -0.0007)
        self.assertGreater(incentive(rule, replace(env, resale_factor=0.4), 0.55), 0)
        self.assertGreater(incentive(ContinuityPolicy(return_periods=0), env, 0.55), 0)
        self.assertGreater(incentive(ContinuityPolicy(supplement_check_pct=0), env, 0.55), 0)
        with self.assertRaises(ValueError):
            Environment(verify=-0.1)

    def test_learning_is_seeded_tracks_roles_and_does_not_assume_compliance(self):
        d, rows = learn(103, 2, ContinuityPolicy())
        self.assertEqual((d, rows), learn(103, 2, ContinuityPolicy()))
        self.assertEqual(len(rows), 8 * 2 * 6)
        self.assertEqual(d["results"]["chosen"]["genuine_delays_per_1000"], 6.25)
        self.assertGreater(d["results"]["stress"]["gain_positive"], 0)
        self.assertEqual(d["results"]["chosen"]["gain_positive"], 0)
        self.assertLess(d["results"]["chosen"]["series"][-1]["update"], 1)
        for r in rows:
            self.assertAlmostEqual(r["relay"] + r["decline"] + r["alter"], 1)
            self.assertLessEqual(r["diversion"], r["alter"])
            self.assertLessEqual(r["restored"], r["returning"])

    def test_participants_amend_terms_and_other_drafts_preserve_them(self):
        for bad in (dict(reserve_pct=101), dict(horizon=4), dict(urgent_entry_pct=-1), dict(target="H123")):
            with self.assertRaises(ValueError):
                ContinuityPolicy(**bad)
        seats = {f"{g}{i}": g for g in ("users", "donors", "helpers") for i in (1, 2)}
        council = Council(seats=seats)
        new = Rulebook(continuity=ContinuityPolicy(horizon=2, urgent_entry_pct=75, return_periods=3))
        p = council.propose(
            "users1", Draft(title="Second month", rationale="Test funded commitments", policy=new)
        )
        council.close_period(1)
        for member in seats:
            council.vote(member, (p.id,))
        council.close_period(2)
        measure = Measure(
            assigned=1, critical=1, waiting_sum=0, hardship_sum=1.0, distance_m=1, reserve=100, audits=1
        )
        for t in (3, 4):
            council.close_period(t, Comparison(period=t, baseline=measure, proposed=measure, changed=0))
        for member in seats:
            council.vote(member, (p.id,))
        council.close_period(5)
        self.assertEqual(council.active.policy, new)
        for member in seats:
            council.prefer(member, Priorities(urgency=50, lottery=50))
        council.close_period(6)
        self.assertEqual(council.candidates[0].policy.continuity, new.continuity)
