"""Synthetic households, scripted members and simulated field observations."""

from __future__ import annotations

from random import Random

from .allocation import Assignment, Finding, Intake, Kit, Need, Point
from .council import Council, Draft
from .incentives import Contract, Rules
from .office import Commons, advance
from .policy import Priorities, Procedure, Rulebook
from .rounds import Inspection, Receipt, Result


def demo_seats() -> dict[str, str]:
    return {
        f"{letter}{i}": group
        for letter, group in zip("ABCD", ("community", "donors", "field", "observers"))
        for i in range(1, 4)
    }


def sample_batch(period: int, *, kits: int = 4, grant: int = 100) -> Intake:
    site = Point(lat=39.91, lng=116.4)
    families = [f"H{i}" for i in range(1, 9)]
    findings = []
    for i, h in enumerate(families):
        need = Need(
            category="Food",
            critical=i < 2,
            poverty_score=(6 * i + 4) % 11 / 10,
            site=Point(lat=39.91, lng=116.4 + i * 0.01),
        )
        findings.append(Finding(household=h, source="registry", need=need))
        findings.append(Finding(household=h, source="outreach", need=need if i != 6 else None))
        if i == 6:  # 两个来源不一致，独立复核渠道在封单前补充了相同的核验结论。
            findings.append(Finding(household=h, source="review", need=need))
    return Intake(
        period=period,
        requests=tuple(families + ["H1", "unknown"]),
        findings=tuple(findings),
        arrivals=tuple(
            Kit(id=f"R{period}K{i}", category="Food", site=site, through=period + 1)
            for i in range(1, kits + 1)
        ),
        grant=grant,
    )


class SimulatedEvidence:
    """Keep delivery outcomes and future audits hidden from the allocator."""

    def __init__(
        self, rules: Rules, seed: int, *, diverted: tuple[str, ...] = (), missing: tuple[str, ...] = ()
    ) -> None:
        self.rules = rules
        self.rng = Random(seed)
        self.diverted = set(diverted)
        self.missing = set(missing)

    def receipts(self, period: int, orders: tuple[Assignment, ...], terms: Contract) -> tuple[Receipt, ...]:
        # 压测最坏情况，转移者甚至能伪造双边一致的回执。
        return tuple(
            Receipt(period=period, kit=a.kit, household=a.household, carrier=True, recipient=True)
            for a in orders
            if a.kit not in self.missing
            and (
                a.kit in self.diverted
                or not self.rules.proof_loss_pct
                or self.rng.randrange(100) >= self.rules.proof_loss_pct
            )
        )

    def inspect(self, period: int, sample: tuple[Assignment, ...]) -> tuple[Inspection, ...]:
        checks = []
        for a in sample:
            p = self.rules.detection_pct if a.kit in self.diverted else self.rules.false_alarm_pct
            checks.append(Inspection(period=period, kit=a.kit, passed=self.rng.randrange(100) >= p))
        return tuple(checks)


def next_sample(state: Commons, *, seed: int = 42) -> tuple[Commons, Result]:
    period = state.balance.period + 1
    return advance(
        state,
        sample_batch(period),
        SimulatedEvidence(state.rules, seed + period * 113),
        rehearsal_rng=Random(seed + period),
    )


def seed_discussion(c: Council) -> None:
    first = c.propose(
        "B1",
        Draft(
            title="Prioritize urgent needs",
            rationale="Give urgent cases priority when supplies are scarce.",
            policy=Rulebook(priorities=Priorities(urgency=80, hardship=20, lottery=0)),
        ),
    )
    c.discuss("A2", first.id, "When will households that keep missing out receive help?")
    c.propose(
        "A2",
        Draft(
            title="Give waiting households a better chance",
            parent=first.id,
            rationale="Keep urgency and give half the weight to waiting time.",
            policy=Rulebook(priorities=Priorities(urgency=30, waiting=50, hardship=20, lottery=0)),
        ),
    )
    for member, group in c.seats.items():
        urgency = {"community": 30, "donors": 60, "field": 50, "observers": 40}[group]
        c.prefer(member, Priorities(urgency=urgency, waiting=80 - urgency, hardship=20, lottery=0))


def rehearse_votes(c: Council) -> None:
    """Use scripted preferences to exercise the same procedure on different batches."""
    if c.period == 5:
        c.discuss(
            "C3",
            "P3",
            "Some households still waited through the trial. Give waiting time more weight earlier.",
        )
        c.propose(
            "C3",
            Draft(
                title="Reduce long waits",
                parent="P3",
                rationale="Keep hardship, grant half the waiting points after one round and retain at least 90% of coverage in future trials.",
                policy=Rulebook(
                    priorities=Priorities(urgency=20, waiting=60, hardship=20, lottery=0, wait_half=1),
                    procedure=Procedure(coverage_floor=90),
                ),
            ),
        )
    if c.phase == "vote":
        for member, group in c.seats.items():
            if c.cycle == 1:
                # 单一群体全票支持的 P1 不能单独过关；选择集允许同时同意多份草案。
                choices = ["P1"] if group == "donors" else ["P2"] if group == "community" else []
                if member != "B3":
                    choices.append("P3")
                c.vote(member, tuple(choices))
            else:
                c.vote(member, ("P4",))
    elif c.phase == "confirm":
        for member in c.seats:
            c.vote(member, (c.finalist,) if not member.endswith("3") else ())


def example(periods: int = 11) -> tuple[Commons, Result | None]:
    """Run two deterministic amendment cycles without external identities."""
    state = Commons(council=Council(seats=demo_seats()))
    seed_discussion(state.council)
    result = None
    for _ in range(periods):
        rehearse_votes(state.council)
        state, result = next_sample(state)
    return state, result
