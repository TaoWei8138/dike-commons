"""独立穷举校验分配、激励与履约边界。python -m unittest tests.test_relief_allocation"""

from __future__ import annotations

import itertools
import unittest
from random import Random

from pydantic import ValidationError

from dike import (
    Commons,
    Council,
    DeliveryReview,
    Finding,
    Inspection,
    Intake,
    Kit,
    Need,
    Point,
    Priorities,
    Receipt,
    Rulebook,
    Rules,
    advance,
)
from dike.allocation import distance, priority_order, route, verify, winners
from dike.demo import SimulatedEvidence, demo_seats, next_sample, sample_batch
from dike.incentives import choose_contract, evaluate
from dike.office import _organization, _Round
from dike.org import Action
from dike.rounds import Balance, allocate

POINT = Point(lat=0, lng=0)
URGENT = Rulebook(priorities=Priorities(urgency=100, lottery=0))


def aid_state(**kwargs):
    return Commons(council=Council(seats=demo_seats()), rules=Rules(**kwargs))


class AllocationTests(unittest.TestCase):
    def test_all_512_three_by_three_graphs_and_all_budget_prefixes(self):
        # 独立枚举至多 3x3 的所有匹配，按覆盖数、获配顺位、到期和、距离和排序。
        people = list("abc")
        ids = list("XYZ")
        stock = {k: Kit(id=k, category="Food", site=POINT, through=t) for k, t in zip(ids, (3, 1, 2))}
        for mask in range(1 << 9):
            edges = {
                h: {k: (r * 7 + c * 11) % 17 for c, k in enumerate(ids) if mask & (1 << (3 * r + c))}
                for r, h in enumerate(people)
            }
            sequence = winners(people, edges)
            solutions = []
            for slots in itertools.product([None] + ids, repeat=3):
                pairs = [(h, k) for h, k in zip(people, slots) if k]
                if len({k for _, k in pairs}) < len(pairs) or any(k not in edges[h] for h, k in pairs):
                    continue
                solutions.append(
                    (
                        len(pairs),
                        tuple(bool(k) for k in slots),
                        -sum(stock[k].through for _, k in pairs),
                        -sum(edges[h][k] for h, k in pairs),
                    )
                )
            for n in range(4):
                chosen = sequence[:n]
                pairs = route(chosen, stock, edges)
                observed = (
                    len(pairs),
                    tuple(h in chosen for h in people),
                    -sum(stock[a.kit].through for a in pairs),
                    -sum(a.distance_m for a in pairs),
                )
                self.assertEqual(observed, max(s for s in solutions if s[0] <= n), (mask, n))
                self.assertEqual({a.household for a in pairs}, set(chosen))

    def test_first_household_can_move_to_make_room(self):
        edges = {"a": {"X": 1, "Y": 2}, "b": {"X": 1}, "c": {"X": 1, "Y": 1}}
        self.assertEqual(winners(list("abc"), edges), ["a", "b"])

    def test_priority_is_governed_not_input_order(self):
        batch = sample_batch(1)
        households = list(reversed(sorted(verify(batch)[0])))
        a = allocate(Balance(), batch, Rules(), households, Rulebook())
        b = allocate(Balance(), batch, Rules(), households, URGENT)
        self.assertNotEqual(a.orders, b.orders)
        self.assertEqual({x.household for x in b.orders} & {"H1", "H2"}, {"H1", "H2"})
        changed = batch.model_copy(
            update={
                "requests": batch.requests[::-1] + ("H2",) * 10,
                "arrivals": batch.arrivals[::-1],
                "findings": batch.findings[::-1],
            }
        )
        replay = allocate(Balance(), changed, Rules(), households, URGENT)
        self.assertEqual(b.orders, replay.orders)
        self.assertEqual(replay.duplicates, b.duplicates + 10)
        self.assertIn(("unknown", "needs_evidence"), replay.held)

    def test_no_self_certification_and_independent_correction(self):
        need = Need(category="Food", critical=True, poverty_score=0, site=POINT)
        yes = Finding(source="outreach", household="A", need=need)
        no = Finding(source="registry", household="A", need=None)
        with self.assertRaises(ValidationError):
            Intake(period=1, requests=({"household": "A", "critical": True},))
        with self.assertRaises(ValidationError):
            Kit(id="new", category="Food", site=POINT, through=1, assigned_to="A")
        batch = Intake(period=1, requests=("A",), findings=(yes, yes, no))
        self.assertEqual(verify(batch)[0], {})
        resolved = batch.model_copy(
            update={"findings": (*batch.findings, yes.model_copy(update={"source": "review"}))}
        )
        self.assertEqual(verify(resolved)[0], {"A": need})
        conflict = resolved.model_copy(
            update={"findings": (*resolved.findings, yes.model_copy(update={"need": None}))}
        )
        self.assertEqual(verify(conflict)[0], {})

    def test_zero_is_most_deprived_and_zero_coordinates_are_valid(self):
        needs = {
            h: Need(category="Water", critical=False, poverty_score=p, site=POINT)
            for h, p in [("poor", 0), ("other", 1)]
        }
        rule = Priorities(hardship=100, lottery=0)
        self.assertEqual(priority_order(needs, {}, ["other", "poor"], rule)[0], "poor")
        self.assertGreater(distance(POINT, Point(lat=0, lng=180)), 20_000_000)

    def test_expiry_replay_range_category_and_carry(self):
        first = Intake(
            period=1,
            grant=150,
            arrivals=(
                Kit(id="a", category="Food", site=POINT, through=1),
                Kit(id="b", category="Water", site=POINT, through=2),
                Kit(id="c", category="Food", site=POINT, through=3),
            ),
        )
        state, res = advance(aid_state(), first, None)
        self.assertEqual(len(res.balance.stock), 3)
        with self.assertRaises(ValueError):
            advance(state, first, None)
        with self.assertRaises(ValueError):
            advance(state, Intake(period=2, arrivals=(first.arrivals[0],)), None)
        batch = sample_batch(2, kits=0, grant=0)
        state, res = advance(state, batch, None)
        self.assertEqual(res.plan.queue[0].decision, "out_of_range")
        self.assertEqual(res.expired, ("a",))
        self.assertEqual(res.balance.available, 150)
        self.assertEqual(dict(state.balance.waiting)["H1"], 1)
        state, res = advance(state, Intake(period=3), None)
        self.assertEqual(res.expired, ("b",))
        self.assertEqual(state.balance.waiting, ())

    def test_strict_nonfinite_and_invalid_inputs(self):
        for invalid in (float("nan"), float("inf"), -0.01, 1.01):
            with self.assertRaises(ValidationError):
                Need(category="Food", critical=True, poverty_score=invalid, site=POINT)
        with self.assertRaises(ValidationError):
            Rules(audit_cost=-1)
        with self.assertRaises(ValidationError):
            Intake(period=1, grant=True)
        with self.assertRaises(ValidationError):
            Balance(issued=1)
        with self.assertRaises(ValidationError):
            Priorities(waiting=1)


class RedressTests(unittest.TestCase):
    def setUp(self):
        before = aid_state(false_alarm_pct=0)
        waiting, _ = advance(before, sample_batch(1, kits=0, grant=0), None, rehearsal_rng=Random(1))
        self.state, self.result = advance(
            waiting, sample_batch(2), SimulatedEvidence(waiting.rules, 4), rehearsal_rng=Random(2)
        )
        self.order = self.result.plan.orders[0]
        self.report = DeliveryReview(
            period=2, household=self.order.household, kit=self.order.kit, source="outreach", delivered=False
        )
        self.other = self.report.model_copy(update={"source": "review"})

    def recheck(self, *reports, eligible=True):
        batch = sample_batch(3, kits=0, grant=0) if eligible else Intake(period=3)
        return advance(self.state, batch.model_copy(update={"reviews": reports}), None)

    def test_verified_nonreceipt_corrects_wait_and_count_without_editing_history(self):
        state, result = self.recheck(self.report, self.other, self.report)
        self.assertEqual(result.plan.review.restored, 1)
        self.assertEqual(result.plan.review.previously_credited, 1)
        self.assertEqual(dict(state.balance.waiting)[self.order.household], 3)
        self.assertEqual(state.history[1]["credited"], 4)
        self.assertEqual(state.history[2]["net_credited_to_date"], 3)
        self.assertEqual(self.state.balance.issued, state.balance.issued)
        self.assertEqual(self.state.balance.available, state.balance.available)
        self.assertNotIn(self.order.household, str(state.public()))
        late = sample_batch(4, kits=0).model_copy(update={"reviews": (self.report, self.other)})
        state, result = advance(state, late, None)
        self.assertEqual(result.plan.review.reviewed, 0)
        self.assertEqual(state.balance.overturned, 1)
        self.assertEqual(dict(state.balance.waiting)[self.order.household], 4)

    def test_repeated_wrong_and_disputed_reviews_never_create_priority(self):
        cases = [
            (self.report, self.report),
            (self.report, self.other, self.other.model_copy(update={"delivered": True})),
            (self.report, self.other.model_copy(update={"period": 1})),
            (self.report, self.other.model_copy(update={"kit": "different"})),
            (self.report, self.other.model_copy(update={"household": "different"})),
        ]
        for reports in cases:
            state, result = self.recheck(*reports)
            self.assertEqual(result.plan.review.restored, 0)
            self.assertEqual(state.balance.overturned, 0)
            self.assertEqual(dict(state.balance.waiting)[self.order.household], 1)

    def test_review_alone_cannot_grant_eligibility(self):
        state, result = self.recheck(self.report, self.other, eligible=False)
        self.assertEqual(result.plan.review.undelivered, 1)
        self.assertEqual(result.plan.review.restored, 0)
        self.assertFalse(state.balance.waiting)
        self.assertFalse(result.deliveries)

    def test_nonreceipt_does_not_reverse_a_credit_that_was_never_counted(self):
        s = aid_state()
        s, _ = advance(s, sample_batch(1, kits=0, grant=0), None, rehearsal_rng=Random(1))
        self.state, _ = advance(
            s,
            sample_batch(2),
            SimulatedEvidence(s.rules, 4, missing=(self.order.kit,)),
            rehearsal_rng=Random(2),
        )
        state, result = self.recheck(self.report, self.other)
        self.assertEqual(result.plan.review.restored, 1)
        self.assertEqual(state.balance.overturned, 0)
        self.assertEqual(dict(state.balance.waiting)[self.order.household], 3)


class IncentiveTests(unittest.TestCase):
    def test_compare_to_independent_integer_search(self):
        rng = Random(92)
        for _ in range(350):
            rules = Rules(
                min_fee=rng.randint(1, 7),
                max_fee=rng.randint(7, 22),
                delivery_cost=rng.randrange(5),
                diversion_gain=rng.randrange(6),
                audit_cost=rng.randrange(22),
                audit_capacity=rng.randrange(9),
                detection_pct=rng.randrange(35, 101),
                false_alarm_pct=rng.randrange(16),
                proof_loss_pct=rng.randrange(20),
                outside_option=rng.randrange(8),
                margin=rng.randint(1, 3),
            )
            limit, budget, floor = rng.randint(1, 8), rng.randrange(150), rng.choice([0, 20, 75, 100])
            choices = []
            for n in range(1, limit + 1):
                for k in range(min(rules.audit_capacity, n) + 1):
                    if k * 100 < n * floor:
                        continue
                    for fee in range(rules.min_fee, rules.max_fee + 1):
                        honest = (
                            (1 - rules.proof_loss_pct / 100) * (1 - k / n * rules.false_alarm_pct / 100) * fee
                        )
                        honest -= rules.delivery_cost
                        fraud = (1 - k / n * rules.detection_pct / 100) * fee + rules.diversion_gain
                        cost = fee * n + k * rules.audit_cost
                        if (
                            cost <= budget
                            and honest + 1e-9
                            >= max(fraud, rules.diversion_gain, rules.outside_option) + rules.margin
                        ):
                            choices.append((-n, cost, k, fee))
            plan, _ = choose_contract(rules, limit, budget, audit_floor=floor)
            result = (-plan.orders, plan.reserve, plan.audits, plan.fee) if plan else None
            self.assertEqual(result, min(choices) if choices else None)

    def test_expected_payoffs_and_failure_boundaries(self):
        rules = Rules()
        c, _ = choose_contract(rules, 4, 100)
        self.assertEqual((c.orders, c.audits, c.fee, c.reserve), (4, 2, 15, 100))
        self.assertEqual((c.honest, c.divert, c.advantage), (11.625, 10.625, 1))
        self.assertEqual(evaluate(rules, 4, 0, 15).best_response, "divert")
        self.assertEqual(choose_contract(rules, 4, 100, audit_floor=100)[0].orders, 3)
        for kwargs in (
            {"false_alarm_pct": 85},
            {"diversion_gain": 100},
            {"outside_option": 100},
            {"proof_loss_pct": 100},
            {"audit_capacity": 0},
        ):
            self.assertEqual(choose_contract(Rules(**kwargs), 4, 1000), (None, "no_safe_contract"))
        self.assertEqual(choose_contract(rules, 8, 0), (None, "budget"))
        self.assertEqual(choose_contract(rules, 0, 50), (None, "no_match"))

    def test_adversarial_receipts_and_conflicting_audit(self):
        class Adversarial:
            def receipts(self, period, orders, terms):
                self.sealed = True
                self.orders = orders
                rows = [
                    Receipt(period=period, household=a.household, kit=a.kit, carrier=True, recipient=True)
                    for a in orders
                ]
                return (
                    *rows[:2],
                    rows[0],
                    rows[1].model_copy(update={"recipient": False}),
                    rows[2].model_copy(update={"household": "wrong"}),
                    rows[3].model_copy(update={"period": 5}),
                )

            def inspect(self, period, sample):
                if not self.sealed:
                    raise AssertionError("early audit")
                return tuple(
                    Inspection(period=period, kit=a.kit, passed=p) for a in sample for p in (False, True)
                )

        state = aid_state(audit_cost=0, max_fee=8)
        after, result = advance(state, sample_batch(1), Adversarial(), rehearsal_rng=Random(100))
        self.assertEqual(sum(d.payable for d in result.deliveries), 0)
        self.assertEqual(after.balance.fees, 0)
        self.assertEqual(after.balance.issued, 4)
        self.assertEqual(after.balance.available, 100)
        self.assertFalse(after.balance.stock)
        self.assertEqual(state.balance.period, 0)
        self.assertEqual(len(after.balance.waiting), 4)

    def test_missing_checks_and_receipts_pay_nothing(self):
        class Offline:
            def receipts(self, period, orders, terms):
                raise TimeoutError

            def inspect(self, period, sample):
                raise TimeoutError

        after, result = advance(aid_state(), sample_batch(1), Offline())
        self.assertEqual(result.public()["statuses"], {"no_receipt": 4})
        self.assertEqual(after.balance.available, 60)
        self.assertEqual(result.released, 60)

    def test_fake_receipt_not_equivalent_to_proof(self):
        class NoChecks(SimulatedEvidence):
            def inspect(self, period, sample):
                return ()

        for cls, status in ((SimulatedEvidence, "failed_check"), (NoChecks, "missing_check")):
            state = aid_state(detection_pct=100)
            batch = sample_batch(1)
            ch = cls(state.rules, 42, diverted=tuple(k.id for k in batch.arrivals))
            after, res = advance(state, batch, ch, rehearsal_rng=Random(1))
            self.assertEqual(res.public()["statuses"][status], res.plan.contract.audits)
            self.assertGreater(res.public()["statuses"]["receipted"], 0)
            self.assertEqual(res.public()["checked"], 0)
            self.assertLessEqual(after.balance.credited, 4 - res.plan.contract.audits)

    def test_stage_gate_rights_budget_and_mutation(self):
        r = _Round(aid_state(), sample_batch(1), None, Random(42))
        org = _organization(r)

        def allowed(role, step, **user_input):
            return org.act(Action(actor=role, capability="relief." + step, input=user_input))["permitted"]

        self.assertFalse(allowed("allocator", "plan"))
        self.assertFalse(allowed("intake", "verify", orders=["fake"]))
        self.assertFalse(allowed("inspector", "verify"))
        self.assertTrue(allowed("intake", "verify"))
        self.assertTrue(allowed("allocator", "plan"))
        org.roles["controller"].decision_rights.clear()
        self.assertFalse(allowed("controller", "reserve"))
        org.roles["controller"].decision_rights.append("authorize_budget")
        plan = r.plan
        r.plan = plan.model_copy(update={"orders": ()})
        with self.assertRaises(ValueError):
            allowed("controller", "reserve")
        r.plan = plan
        self.assertTrue(allowed("controller", "reserve"))
        org.roles["field"].authority.spend_limit = 10
        self.assertFalse(allowed("field", "receipts"))

    def test_continuous_conservation_and_replay(self):
        state, duplicate = aid_state(), aid_state()
        for period in range(1, 41):
            state, result = next_sample(state)
            duplicate, _ = next_sample(duplicate)
            self.assertEqual(state.balance.issued, period * 4)
            self.assertEqual(
                state.balance.available + state.balance.checks + state.balance.fees, period * 100
            )
            self.assertEqual(
                result.fee_paid + result.audit_spend + result.released, result.plan.contract.reserve
            )
        self.assertEqual(state, duplicate)


if __name__ == "__main__":
    unittest.main()
