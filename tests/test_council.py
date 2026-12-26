"""验证规则从成员提出到试行、复决、生效、恢复的完整边界。"""

from __future__ import annotations

import unittest
from random import Random

from pydantic import ValidationError

from dike import (
    Commons,
    Council,
    Draft,
    Intake,
    Priorities,
    Procedure,
    Rulebook,
    advance,
)
from dike.council import Version
from dike.demo import SimulatedEvidence, demo_seats, example, next_sample, sample_batch

URGENT = Priorities(urgency=100, lottery=0)
WAIT = Priorities(waiting=100, lottery=0)
POOR = Priorities(hardship=100, lottery=0)


def new_state(**kwargs) -> Commons:
    return Commons(council=Council(seats=demo_seats(), **kwargs))


def propose(c: Council, current: Rulebook | None = None, member="A1"):
    return c.propose(
        member,
        Draft(title="共同测试", rationale="本期关注紧急户", policy=current or Rulebook(priorities=URGENT)),
    )


def endorse(c: Council, *choices: str, count=2) -> None:
    for member in c.seats:
        if int(member[-1]) <= count:
            c.vote(member, tuple(choices))


class ParticipatoryTests(unittest.TestCase):
    def test_two_cycles_bind_real_results(self):
        s, result = example()
        c = s.council
        self.assertEqual([v.effective for v in c.versions], [1, 6, 11])
        self.assertEqual([h["version"] for h in s.history], [0] * 5 + [1] * 5 + [2])
        self.assertEqual(c.proposals["P4"].parent, "P3")
        self.assertEqual(c.proposals["P3"].contributors, c.groups)
        self.assertEqual(
            c.versions[1].policy.priorities, Priorities(urgency=45, waiting=35, hardship=20, lottery=0)
        )
        self.assertEqual(c.active.policy.procedure.coverage_floor, 90)
        self.assertEqual(s.history[-1]["critical_credited"], 0)
        self.assertEqual(result.public()["max_wait"], 1)
        observation = s.history[-1]["observation"]
        self.assertEqual(
            (observation["previous"], observation["candidate"], observation["proposal"]), (1, 2, "P4")
        )
        self.assertIsNone(observation["restored_for"])
        self.assertEqual(observation["comparison"]["baseline"]["critical"], 2)
        self.assertEqual(observation["comparison"]["proposed"]["critical"], 0)
        self.assertEqual(set(s.history[0]["previews"]), {"P1", "P2", "P3"})
        self.assertEqual(Commons.model_validate_json(s.model_dump_json()), s)

    def test_preferences_group_weight_is_independent_of_group_size(self):
        seats = {f"{i}-{j}": str(i) for i, n in enumerate((3, 3, 6, 48)) for j in range(n)}
        c = Council(seats=seats)
        for m, g in seats.items():
            c.prefer(m, URGENT)
            c.prefer(m, WAIT if g == "3" else URGENT)
        c.close_period(1)
        self.assertEqual(c.phase, "vote")
        (p,) = c.candidates
        self.assertEqual(p.policy.priorities, Priorities(urgency=75, waiting=25, lottery=0))
        self.assertEqual(sum(p.contributors.values()), 60)
        with self.assertRaises(ValueError):
            c.prefer("0-1", WAIT)

    def test_five_thousand_seats_exact_threshold(self):
        seats = {f"{group}{i}": group for group in "ABCD" for i in range(1250)}
        c = Council(seats=seats)
        for member, group in seats.items():
            urgency = {"A": 10, "B": 20, "C": 60, "D": 90}[group]
            c.prefer(member, Priorities(urgency=urgency, waiting=100 - urgency, lottery=0))
        c.close_period(1)
        (p,) = c.candidates
        self.assertEqual(p.policy.priorities, Priorities(urgency=45, waiting=55, lottery=0))
        for member in seats:
            if int(member[1:]) < 750:
                c.vote(member, (p.id,))
        self.assertTrue(c.tally(p).passed)
        c.vote("A1", ())
        self.assertFalse(c.tally(p).passed)
        c.vote("A1", (p.id,))
        c.close_period(2)
        self.assertEqual(c.finalist, p.id)

    def test_incomplete_preferences_do_not_impersonate_community(self):
        c = new_state().council
        for m in c.seats:
            if not m.startswith("D"):
                c.prefer(m, URGENT)
        c.close_period(1)
        self.assertEqual(c.proposals, {})
        self.assertEqual(c.phase, "draft")
        self.assertFalse(c.preferences)

    def test_closed_voters_no_cumulative_votes_no_unsealed_data(self):
        c = new_state().council
        with self.assertRaises(PermissionError):
            propose(c, member="intruder")
        propose(c)
        with self.assertRaises(ValueError):
            c.vote("B1", ("P1",))
        c.close_period(1)
        with self.assertRaises(ValueError):
            propose(c, Rulebook(priorities=WAIT))
        with self.assertRaises(ValueError):
            c.vote("A1", ("P1", "P1"))
        with self.assertRaises(ValueError):
            c.vote("A1", ("P999",))
        for m in ("A1", "A2", "A3"):
            for _ in range(5):
                c.vote(m, ("P1",))
        self.assertEqual(c.public("A1")["my_ballot"], ("P1",))
        self.assertIsNone(c.public("B1")["my_ballot"])
        self.assertNotIn("ballots", c.public())
        self.assertFalse(c.events[-1].tallies)
        c.vote("A2", ())
        c.close_period(2)
        self.assertEqual(c.events[-1].tallies[0].counts["community"], 2)
        self.assertEqual(c.events[-1].outcome, "no_consensus")
        self.assertEqual(c.active.version, 0)
        self.assertFalse(c.ballots)

    def test_concentrated_donations_cannot_win_and_ties_preserve_status_quo(self):
        c = new_state().council
        propose(c)
        propose(c, Rulebook(priorities=WAIT), member="B1")
        c.close_period(1)
        for member in c.seats:
            c.vote(member, ("P1", "P2"))
        c.close_period(2)
        self.assertEqual(c.events[-1].outcome, "tie")
        self.assertEqual(c.phase, "draft")
        self.assertEqual(len(c.versions), 1)

    def test_worst_group_then_group_mean(self):
        seats = {f"{g}{i}": g for g in "ABCD" for i in range(5)}
        c = Council(seats=seats)
        propose(c)
        propose(c, Rulebook(priorities=WAIT), member="B1")
        c.close_period(1)
        for member, group in seats.items():
            n = int(member[-1])
            # P1 有 18 票但最弱组只有 3/5。P2 有 16 票，最弱组 4/5。
            yes1 = group != "D" or n < 3
            yes2 = n < 4
            c.vote(member, tuple(k for k, supported in [("P1", yes1), ("P2", yes2)] if supported))
        c.close_period(2)
        self.assertEqual(c.finalist, "P2")

    def test_multi_proposal_voting_can_reward_strategic_omission(self):
        # 诚实接受两份优于现状的方案会导致平票；若 A1 更喜欢 P1，单选反而有利。
        c = new_state().council
        propose(c)
        propose(c, Rulebook(priorities=WAIT), member="B1")
        c.close_period(1)
        endorse(c, "P1", "P2", count=3)
        strategic = c.model_copy(deep=True)
        strategic.vote("A1", ("P1",))
        c.close_period(2)
        strategic.close_period(2)
        self.assertEqual(c.events[-1].outcome, "tie")
        self.assertTrue(all(t.passed for t in strategic.events[-1].tallies))
        self.assertEqual(strategic.finalist, "P1")

    def test_final_binary_ballot_monotone_for_every_other_vote_profile(self):
        # 势均力敌、单组反对及无人出席均包含在 2^8 种其他人投票组合内。
        seats = {f"{g}{j}": g for g in "ABC" for j in range(1, 4)}
        state = Commons(council=Council(seats=seats))
        propose(state.council)
        for _ in range(4):
            if state.council.phase == "vote":
                endorse(state.council, "P1")
            state, _ = next_sample(state)
        self.assertEqual(state.council.phase, "confirm")
        for mask in range(1 << (len(seats) - 1)):
            c = state.council.model_copy(deep=True)
            for j, m in enumerate(sorted(set(seats) - {"A1"})):
                c.vote(m, ("P1",) if mask & (1 << j) else ())
            c.vote("A1", ())
            without = c.tally(c.proposals["P1"])
            c.vote("A1", ("P1",))
            with_yes = c.tally(c.proposals["P1"])
            self.assertLessEqual(without.passed, with_yes.passed)
            self.assertEqual(with_yes.counts["A"], without.counts["A"] + 1)

    def test_procedure_change_cannot_lower_own_threshold(self):
        seats = {f"{g}{i}": g for g in "ABCD" for i in range(5)}
        c = Council(seats=seats)
        propose(c, Rulebook(procedure=Procedure(support_pct=51, vote_rounds=2)))
        c.close_period(1)
        endorse(c, "P1", count=2)  # 3/5，普通案刚达标，修程序不足
        c.close_period(2)
        self.assertEqual(c.events[-1].tallies[0].required["A"], 4)
        self.assertEqual(c.events[-1].outcome, "no_consensus")
        self.assertEqual(c.active.policy.procedure.support_pct, 60)

    def test_trial_does_not_carry_votes_or_spend_twice(self):
        s = new_state()
        propose(s.council)
        s, _ = next_sample(s)
        endorse(s.council, "P1")
        s, _ = next_sample(s)
        original = s.council.active
        with self.assertRaises(ValueError):
            s.council.vote("A1", ("P1",))
        for _ in range(2):
            s, res = next_sample(s)
            self.assertEqual(res.balance.issued, res.balance.period * 4)
            self.assertEqual(s.council.active, original)
            self.assertFalse(s.council.ballots)
        self.assertEqual(s.council.phase, "confirm")
        s, _ = next_sample(s)
        self.assertEqual(s.council.events[-1].outcome, "not_confirmed")
        self.assertEqual(s.council.active, original)

    def test_no_evidence_no_activation(self):
        s = new_state()
        propose(s.council)
        for period in range(1, 5):
            if period == 2:
                endorse(s.council, "P1")
            s, _ = advance(s, Intake(period=period), None)
        self.assertEqual(s.council.events[-1].outcome, "no_evidence")
        self.assertEqual(s.council.phase, "draft")

    def test_trial_floor_and_feedback(self):
        s = new_state()
        p = propose(s.council, Rulebook(priorities=URGENT, audit_floor=100))
        s, _ = next_sample(s)
        endorse(s.council, p.id)
        s, _ = next_sample(s)
        s, _ = next_sample(s)
        self.assertEqual(s.council.phase, "draft")
        self.assertEqual(s.council.events[-1].outcome, "coverage_floor")
        self.assertEqual(s.council.active.version, 0)
        s.council.discuss("C2", p.id, "本期逐单核查只够三单，建议降低下限。")
        revision = s.council.propose(
            "B1",
            Draft(
                title="降低核查下限",
                rationale="保留经费",
                parent=p.id,
                policy=Rulebook(priorities=URGENT, audit_floor=50),
            ),
        )
        self.assertEqual(revision.parent, p.id)
        self.assertEqual(s.council.proposals[p.id], p)

    def test_restore_before_dispatch_even_when_proposal_would_lower_protection(self):
        # 高预算试行期间每份均能查。实际生效时预算收缩，改用原版，然后才允许派单。
        s = new_state()
        p = propose(s.council, Rulebook(audit_floor=100, procedure=Procedure(coverage_floor=0)))
        for period in range(1, 6):
            if s.council.phase in ("vote", "confirm"):
                endorse(s.council, p.id)
            batch = sample_batch(period, grant=112 if period in (3, 4) else 100)
            s, _ = advance(s, batch, SimulatedEvidence(s.rules, 1), rehearsal_rng=Random(period))
        self.assertEqual(s.council.active.version, 1)
        self.assertEqual(s.council.active.policy.procedure.coverage_floor, 0)
        batch = sample_batch(6, grant=100 - s.balance.available)
        s, out = advance(s, batch, SimulatedEvidence(s.rules, 1), rehearsal_rng=Random(6))
        self.assertEqual(s.council.active.restored, 0)
        self.assertEqual(s.council.events[-1].outcome, "restored_coverage_floor")
        self.assertEqual(s.history[-1]["version"], 2)
        self.assertEqual(s.history[-1]["observation"]["restored_for"], "coverage_floor")
        self.assertEqual(s.history[-1]["observation"]["comparison"]["proposed"]["assigned"], 3)
        self.assertEqual((out.plan.contract.orders, out.plan.contract.audits), (4, 2))

    def test_longer_windows_and_missing_compare(self):
        book = Rulebook(procedure=Procedure(draft_rounds=2, vote_rounds=2))
        c = new_state(versions=[Version(version=0, policy=book, effective=1)]).council
        propose(c, Rulebook(priorities=URGENT, procedure=book.procedure))
        c.close_period(1)
        self.assertEqual(c.remaining, 1)
        c.close_period(2)
        endorse(c, "P1")
        c.close_period(3)
        self.assertEqual(c.phase, "vote")
        c.close_period(4)
        with self.assertRaises(ValueError):
            c.close_period(5)
        self.assertEqual(c.period, 4)

    def test_next_vote_cannot_shorten_live_probation(self):
        old = Rulebook(procedure=Procedure(trial_rounds=7))
        fast = Procedure(trial_rounds=1)
        s = new_state(versions=[Version(version=0, policy=old, effective=1)])
        propose(s.council, Rulebook(priorities=URGENT, procedure=fast))
        for _ in range(10):
            if s.council.phase in ("vote", "confirm"):
                endorse(s.council, "P1")
            s, _ = next_sample(s)
        self.assertEqual(s.council.active.effective, 11)
        propose(s.council, Rulebook(priorities=WAIT, procedure=fast))
        for _ in range(3):
            if s.council.phase == "vote":
                endorse(s.council, "P2")
            s, _ = next_sample(s)
        self.assertEqual((s.council.phase, s.council.remaining), ("confirm", 4))
        endorse(s.council, "P2")
        for _ in range(4):
            self.assertEqual(s.council.active.version, 1)
            s, _ = next_sample(s)
            self.assertEqual(s.history[-1]["observation"]["candidate"], 1)
        self.assertEqual(s.council.active.effective, 18)

    def test_reject_invalid_gov_inputs(self):
        for cfg in [{"support_pct": 49}, {"trial_rounds": 0}, {"support_pct": 60.5}, {"auto_win": True}]:
            with self.assertRaises(ValidationError):
                Procedure(**cfg)
        with self.assertRaises(ValidationError):
            Council(seats={"A": "A", "B": "B"})
        with self.assertRaises(ValidationError):
            Draft(title="    ", rationale="test", policy=Rulebook())


if __name__ == "__main__":
    unittest.main()
