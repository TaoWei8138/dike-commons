"""Role isolation, newcomer protections, appeals and paired inspection trials."""

import unittest
from dataclasses import replace

from dike import CarePolicy, Council, Draft, Priorities, Rulebook
from dike.agency import Desk, Filing, Ledger, Observation, Standing, sample_checks
from dike.agency_trial import MODES, evaluate, population, trial
from dike.claims import generate
from dike.council import Comparison, Measure


def filing(case="episode", period=1, helper="H", applicant="P"):
    return Filing(case=case, period=period, applicant=applicant, helper=helper, channel="visit", witness="W")


def seen(f, role="helper", result="accurate", i=1, **changes):
    fields = dict(
        case=f.case,
        role=role,
        subject=f.account(role)[0],
        observer=f"observer{i}",
        origin=f"record{i}",
        result=result,
    )
    return Observation(**(fields | changes))


def adverse(f, role="helper"):
    return tuple(seen(f, role, "deliberate", i) for i in range(3))


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.c = generate(289)[0]
        self.desk = Desk()
        self.desk.refer(self.c, "P")
        self.f = filing(self.c.id, self.c.day)

    def test_unconfirmed_tip_goes_to_outreach_only_and_duplicates_merge(self):
        self.assertEqual(self.desk.outreach, [self.c.id])
        with self.assertRaises(ValueError):
            self.desk.packet(self.c)
        with self.assertRaises(ValueError):
            self.desk.filing(self.c.id)
        with self.assertRaises(ValueError):
            self.desk.refer(self.c, "other")
        self.assertEqual(self.desk.refer(replace(self.c, id="other"), "P"), self.c.id)
        self.desk.confirm(self.c, self.f)
        self.assertEqual(self.desk.outreach, [])
        self.assertEqual(self.desk.packet(self.c), self.c.public())

    def test_offline_confirmation_and_replacement_do_not_change_priority_or_authorize_pickup(self):
        self.desk.confirm(self.c, self.f)
        for channel, helper in (("phone", "new"), ("paper", None), ("online", None)):
            witness = "W" if channel != "online" else None
            receipt = Filing(
                case=self.c.id,
                period=self.c.day,
                channel=channel,
                applicant="P",
                helper=helper,
                witness=witness,
            )
            self.desk.confirm(self.c, receipt)
            self.assertEqual(self.desk.filing(self.c.id), receipt)
            self.assertEqual(self.desk.packet(self.c, followup=True), self.c.public(followup=True))
        for diff in (
            {"witness": None},
            {"witness": "P"},
            {"witness": "H"},
            {"helper": "P"},
            {"payee": "H"},
            {"priority": "today"},
            {"score": 100},
        ):
            with self.assertRaises(ValueError):
                Filing(**(self.f.model_dump() | diff))

    def test_tampering_or_reusing_consent_on_another_day_is_rejected(self):
        self.desk.confirm(self.c, self.f)
        for change in (
            {"requested": self.c.requested + 1},
            {"story": "other"},
            {"day": self.c.day + 1},
            {"site": "elsewhere"},
        ):
            with self.assertRaises(ValueError):
                self.desk.packet(replace(self.c, **change))
        with self.assertRaises(ValueError):
            self.desk.confirm(self.c, filing(self.c.id, self.c.day + 1))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.f = filing()
        self.book = Ledger(CarePolicy())

    def test_applicant_misconduct_does_not_taint_helper_or_other_role(self):
        a, b, c = adverse(self.f, "applicant")
        self.book.record(self.f, "applicant", (a, b), confirmation=c)
        self.book.record(self.f, "helper", (seen(self.f, result="disclosed_uncertainty"),))
        self.assertEqual(self.book.standing(("P", "applicant"), 2), Standing(0, False, True))
        self.assertEqual(self.book.standing(("P", "helper"), 2), Standing(0, False, False))
        self.assertEqual(self.book.standing(("H", "helper"), 2), Standing(1, False, False))
        self.assertEqual(self.book.standing(("H", "applicant"), 2), Standing(0, False, False))

    def test_thanks_are_capped_and_corrections_equal_first_time_accuracy(self):
        for t, result in enumerate(("corrected", "accurate", "disclosed_uncertainty"), 1):
            for i in range(5):
                f = filing(f"case{t}_{i}", t)
                self.book.record(f, "helper", (seen(f, result=result),))
        self.assertEqual(self.book.standing(("H", "helper"), 2), Standing(1, False, False))
        self.assertEqual(self.book.standing(("H", "helper"), 4), Standing(3, True, False))
        self.assertEqual(self.book.standing(("H", "helper"), 8), Standing(2, False, False))
        self.assertEqual(self.book.standing(("H", "helper"), 10), Standing(0, False, False))
        with self.assertRaises(ValueError):
            self.book.record(f, "helper", (seen(f),))

    def test_no_double_counting_one_record_or_one_observer(self):
        x, y, z = adverse(self.f)
        for pair in (
            (),
            (x,),
            (x, x),
            (x, seen(self.f, result="deliberate", i=3, origin=x.origin)),
            (x, seen(self.f, result="deliberate", i=3, observer=x.observer)),
            (x, y, seen(self.f, i=4)),
            (seen(self.f, result="unresolved"),),
        ):
            book = Ledger(CarePolicy(auto_review=False))
            self.assertEqual(book.record(self.f, "helper", pair).verdict, "unresolved")
        # Two observations without a fresh review do not suffice under the default policy.
        self.assertEqual(self.book.record(self.f, "helper", (x, y)).verdict, "unresolved")
        with self.assertRaises(ValueError):
            Ledger(CarePolicy()).record(
                self.f, "helper", (x, y), confirmation=z.model_copy(update={"origin": x.origin})
            )

    def test_no_self_certification_and_no_transfer_of_evidence(self):
        for invalid in (
            seen(self.f, observer="H"),
            seen(self.f, origin="P"),
            seen(self.f, observer="W"),
            seen(self.f, role="applicant"),
            seen(self.f, case="other"),
            seen(self.f, subject="other"),
        ):
            with self.assertRaises(ValueError):
                self.book.record(self.f, "helper", (invalid,))
        with self.assertRaises(ValueError):
            seen(self.f, result="rejected_by_model")

    def test_inconclusive_review_or_successful_offline_appeal_clears_enhanced_checks(self):
        x, y, z = adverse(self.f)
        self.book.record(self.f, "helper", (x, y), confirmation=z)
        key = self.f.case, "helper"
        self.assertTrue(self.book.standing(("H", "helper"), 2).extra_check)
        self.assertFalse(self.book.standing(("P", "applicant"), 2).extra_check)
        with self.assertRaises(ValueError):
            self.book.contest(key, "P", "phone")
        self.book.contest(key, "H", "paper")
        self.assertFalse(self.book.standing(("H", "helper"), 2).extra_check)
        with self.assertRaises(ValueError):
            self.book.resolve(key, x)
        self.book.resolve(key, seen(self.f, result="unresolved", i=4))
        self.assertFalse(self.book.standing(("H", "helper"), 2).extra_check)

    def test_upheld_appeal_cannot_extend_original_expiry(self):
        x, y, z = adverse(self.f)
        self.book.record(self.f, "helper", (x, y), confirmation=z)
        key = self.f.case, "helper"
        self.book.contest(key, "H", "visit")
        self.book.resolve(key, seen(self.f, result="deliberate", i=4))
        self.assertEqual(
            [self.book.standing(("H", "helper"), t).extra_check for t in range(1, 6)],
            [False, True, True, False, False],
        )

    def test_random_floor_keeps_slots_even_under_full_pressure(self):
        draw = [(str(i), "applicant") for i in range(10)]
        self.assertEqual(sample_checks(draw, set(draw[5:]), 5, CarePolicy()), draw[:3] + draw[5:7])
        self.assertEqual(sample_checks(draw, set(draw[5:]), 5, CarePolicy(random_share=100)), draw[:5])
        with self.assertRaises(ValueError):
            sample_checks(draw + draw, set(), 3, CarePolicy())
        with self.assertRaises(ValueError):
            CarePolicy(random_share=0)
        with self.assertRaises(ValueError):
            CarePolicy(recognition_periods=7)

    def test_role_slots_rotate_and_cannot_cross_charge_the_other_role(self):
        people = [(str(i), "applicant") for i in range(10)]
        helpers = [(str(i), "helper") for i in range(10)]
        draw = people + helpers
        seen_people = 0
        for t in range(1, 5):
            policy = CarePolicy(applicant_share=25)
            picked = sample_checks(draw, set(people[4:]), 7, policy, period=t)
            baseline = sample_checks(draw, set(), 7, policy, period=t)
            self.assertEqual(len(picked), 7)
            self.assertEqual(set(picked) & set(helpers), set(baseline) & set(helpers))
            seen_people += len(set(picked) & set(people))
        self.assertEqual(seen_people, 7)
        self.assertEqual(len(sample_checks(people[:1] + helpers, set(), 6, CarePolicy())), 6)

    def test_policy_can_be_amended_without_changing_aid_or_reset_by_joint_draft(self):
        seats = {f"{g}{i}": g for g in ("users", "donors", "helpers") for i in (1, 2)}
        council = Council(seats=seats)
        new = Rulebook(care=CarePolicy(random_share=75))
        p = council.propose(
            "users1", Draft(title="More lottery slots", rationale="Reach newcomers", policy=new)
        )
        council.close_period(1)
        for seat in seats:
            council.vote(seat, (p.id,))
        council.close_period(2)
        measure = Measure(
            assigned=2, critical=1, waiting_sum=3, hardship_sum=1.0, distance_m=1, reserve=100, audits=1
        )
        for t in (3, 4):
            council.close_period(t, Comparison(period=t, baseline=measure, proposed=measure, changed=0))
        for seat in seats:
            council.vote(seat, (p.id,))
        council.close_period(5)
        self.assertEqual(council.active.policy, new)
        for seat in seats:
            council.prefer(seat, Priorities(urgency=50, lottery=50))
        council.close_period(6)
        self.assertEqual(council.candidates[0].policy.care, new.care)


class PairedTests(unittest.TestCase):
    def test_same_draws_roles_budget_and_reproducibility(self):
        stats, rows = trial(77, 3, [6, 12], CarePolicy())
        self.assertEqual((stats, rows), trial(77, 3, [6, 12], CarePolicy()))
        self.assertEqual(len(rows), len(MODES) * 12)
        self.assertEqual({r["pool"] for r in rows}, {"shared", "by_role"})
        for cap, modes in stats["totals"].items():
            self.assertEqual(len({x["faults"] for x in modes.values()}), 1)
            for x in modes.values():
                self.assertEqual(x["checks"], 3 * 12 * cap)
                self.assertEqual(x["faults"], x["detected"] + x["missed"])
                self.assertEqual(x["source_checks"], 2 * x["checks"] + x["appeals"] + x["automatic_reviews"])
                self.assertEqual(x["false_flags"], x["cleared"] + x["false_remaining"])
            self.assertEqual(modes["separate"]["spillover"], 0)
            self.assertEqual(modes["random"]["innocent_extra"], 0)
            self.assertEqual(modes["automatic"]["spillover"], 0)

    def test_same_help_receives_same_treatment_for_accurate_and_exaggerated_applicants(self):
        for auto in (True, False):
            stats, _ = trial(151, 4, [5, 12], CarePolicy(auto_review=auto, applicant_share=40))
            self.assertGreater(stats["served"], 0)
            for groups in stats["probes"].values():
                for kind in ("checks", "thanks", "recognized"):
                    result = groups["separate"]
                    self.assertEqual(result["changed_" + kind], 0)
                    self.assertEqual(result["accurate_" + kind], result["inflated_" + kind])

    def test_when_all_action_checks_are_random_separate_matches_uniform(self):
        seasons = population(257)
        cfg = CarePolicy(random_share=100)
        self.assertEqual(evaluate(seasons, cfg, "random", 12), evaluate(seasons, cfg, "separate", 12))
