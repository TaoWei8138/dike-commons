"""Draft, vote, run a shadow trial, confirm and activate a policy."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .allocation import Key, Record
from .policy import Priorities, Procedure, Rulebook
from .rounds import Plan

Phase = Literal["draft", "vote", "trial", "confirm"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]


class Draft(Record):
    title: Title
    rationale: Text
    policy: Rulebook
    parent: Key | None = None


class Proposal(Draft):
    id: Key
    author: Key
    cycle: int
    base: int
    contributors: dict[Key, int] | None = None


class Comment(Record):
    author: Key
    proposal: Key
    period: int
    text: Text


class Version(Record):
    version: int
    effective: int
    policy: Rulebook
    proposal: Key | None = None
    restored: int | None = None


class Measure(Record):
    assigned: int
    critical: int
    waiting_sum: int
    hardship_sum: float
    distance_m: int
    reserve: int
    audits: int

    @classmethod
    def of(cls, plan: Plan) -> "Measure":
        selected = [e for e in plan.queue if e.decision == "assigned"]
        return cls(
            assigned=len(selected),
            critical=sum(e.critical for e in selected),
            waiting_sum=sum(e.waiting for e in selected),
            hardship_sum=round(sum(1 - e.poverty_score for e in selected), 4),
            distance_m=sum(a.distance_m for a in plan.orders),
            reserve=plan.contract.reserve if plan.contract else 0,
            audits=plan.contract.audits if plan.contract else 0,
        )


class Comparison(Record):
    period: int
    baseline: Measure
    proposed: Measure
    changed: int  # 两组受益家庭的对称差

    @classmethod
    def compare(cls, original: Plan, proposed: Plan) -> "Comparison":
        if original.period != proposed.period or original.budget != proposed.budget:
            raise ValueError("comparison must use the same period and budget")
        changed = {a.household for a in original.orders} ^ {a.household for a in proposed.orders}
        return cls(
            period=original.period,
            baseline=Measure.of(original),
            proposed=Measure.of(proposed),
            changed=len(changed),
        )

    def violation(self, limits: Procedure) -> str | None:
        if 100 * self.proposed.assigned < limits.coverage_floor * self.baseline.assigned:
            return "coverage_floor"
        if 100 * self.proposed.critical < limits.critical_floor * self.baseline.critical:
            return "critical_floor"
        return None


class Tally(Record):
    proposal: Key
    sizes: dict[Key, int]
    counts: dict[Key, int]
    required: dict[Key, int]
    passed: bool


class Event(Record):
    period: int
    cycle: int
    phase: Phase
    outcome: str
    proposal: Key | None = None
    tallies: tuple[Tally, ...] = ()
    comparison: Comparison | None = None


class Council(BaseModel):
    """At most one version per cycle. Distinct seats are an input assumption."""

    model_config = ConfigDict(extra="forbid")
    seats: dict[Key, Key] = Field(max_length=5000)
    versions: list[Version] = Field(
        default_factory=lambda: [Version(version=0, effective=1, policy=Rulebook())]
    )
    period: int = 0
    cycle: int = 1
    phase: Phase = "draft"
    elapsed: int = 0
    proposals: dict[Key, Proposal] = Field(default_factory=dict)
    comments: list[Comment] = Field(default_factory=list)
    preferences: dict[Key, Priorities] = Field(default_factory=dict)
    ballots: dict[Key, tuple[Key, ...]] = Field(default_factory=dict)
    finalist: Key | None = None
    events: list[Event] = Field(default_factory=list)

    @model_validator(mode="after")
    def constituencies(self) -> "Council":
        if len(self.groups) < 3 or min(self.groups.values()) < 2:
            raise ValueError("At least three groups of two distinct seats each are required")
        return self

    @property
    def groups(self) -> dict[str, int]:
        return dict(sorted(Counter(self.seats.values()).items()))

    @property
    def active(self) -> Version:
        return self.versions[-1]

    @property
    def candidates(self) -> list[Proposal]:
        return [p for p in self.proposals.values() if p.cycle == self.cycle]

    @property
    def remaining(self) -> int:
        remaining = getattr(self.active.policy.procedure, f"{self.phase}_rounds") - self.elapsed
        if self.phase == "confirm":
            previous = self.probation_baseline()
            if previous:
                # 缩短试行期的修订也要完整接受前一版约定的生效观察。
                observed = self.period + 1 - self.active.effective
                remaining = max(remaining, previous.policy.procedure.trial_rounds - observed)
        return remaining

    def _member(self, member: str) -> None:
        if member not in self.seats:
            raise PermissionError("Unknown seat")

    def propose(self, member: str, draft: Draft) -> Proposal:
        self._member(member)
        if self.phase != "draft":
            raise ValueError("Drafting has closed for this round")
        if draft.parent and draft.parent not in self.proposals:
            raise ValueError("Unknown parent proposal")
        if draft.policy == self.active.policy or any(draft.policy == p.policy for p in self.candidates):
            raise ValueError("Rule already active or proposed")
        if sum(p.author == member for p in self.candidates) >= 2:
            raise ValueError("At most two drafts per seat per round")
        proposal = Proposal(
            id=f"P{len(self.proposals) + 1}",
            author=member,
            cycle=self.cycle,
            base=self.active.version,
            **draft.model_dump(),
        )
        self.proposals[proposal.id] = proposal
        return proposal

    def prefer(self, member: str, priorities: Priorities) -> None:
        self._member(member)
        if self.phase != "draft":
            raise ValueError("Joint drafting has closed")
        if priorities.wait_half != self.active.policy.priorities.wait_half:
            raise ValueError("Changing the waiting curve requires a separate proposal")
        self.preferences[member] = priorities

    def _synthesize(self) -> None:
        """Average within each group, then across groups. Round by largest remainders."""
        groups = self.groups
        counts = Counter(self.seats[m] for m in self.preferences)
        if any(counts[g] < 2 or counts[g] * 2 < n for g, n in groups.items()):
            if self.preferences:
                self._log("insufficient_preferences")
            return
        fields = ("urgency", "waiting", "hardship", "lottery")
        scores = {
            key: sum(
                Fraction(getattr(v, key), counts[self.seats[m]] * len(groups))
                for m, v in self.preferences.items()
            )
            for key in fields
        }
        weights = {key: int(score) for key, score in scores.items()}
        rank = sorted(fields, key=lambda k: scores[k] - weights[k], reverse=True)
        for key in rank[: 100 - sum(weights.values())]:
            weights[key] += 1
        current = self.active.policy
        priorities = Priorities(**weights, wait_half=current.priorities.wait_half)
        policy = Rulebook(priorities=priorities, audit_floor=current.audit_floor, procedure=current.procedure)
        existing = next((p for p in self.candidates if p.policy == policy), None)
        if policy == current or existing:
            self._log("same_as_existing", proposal=existing.id if existing else None)
            return
        proposal = Proposal(
            id=f"P{len(self.proposals) + 1}",
            title="Joint proposal",
            author="assembly",
            rationale=f"{len(self.preferences)} participants. Each group contributes its mean with equal weight.",
            policy=policy,
            cycle=self.cycle,
            base=self.active.version,
            contributors=dict(counts),
        )
        self.proposals[proposal.id] = proposal
        self._log("synthesized", proposal=proposal.id)

    def discuss(self, member: str, proposal: str, text: str) -> None:
        self._member(member)
        if proposal not in self.proposals:
            raise ValueError("Unknown proposal")
        if sum(c.period == self.period and c.author == member for c in self.comments) >= 10:
            raise ValueError("Comment limit reached")
        self.comments.append(Comment(author=member, proposal=proposal, period=self.period, text=text))

    def vote(self, member: str, approvals: tuple[str, ...]) -> None:
        self._member(member)
        if self.phase not in ("vote", "confirm"):
            raise ValueError("Voting is closed")
        options = {self.finalist} if self.phase == "confirm" else {p.id for p in self.candidates}
        if len(set(approvals)) != len(approvals) or not set(approvals) <= options:
            raise ValueError("Each option must be on this ballot and selected at most once")
        # 可改票，后一次覆盖前一次。空票表示维持现状。
        self.ballots[member] = tuple(sorted(approvals))

    def tally(self, proposal: Proposal) -> Tally:
        """Count all seats. Procedural amendments also require two thirds in every group."""
        return self.count_support(
            proposal.id,
            {m for m, ballot in self.ballots.items() if proposal.id in ballot},
            protected=proposal.policy.procedure != self.active.policy.procedure,
        )

    def count_support(self, subject: str, supporters: set[str], *, protected: bool) -> Tally:
        """Preserve the electorate and thresholds at the time of each tally."""
        procedure = self.active.policy.procedure
        sizes = self.groups
        required = {}
        support = Counter(self.seats[m] for m in supporters)
        for group, n in sizes.items():
            threshold = (n * procedure.support_pct + 99) // 100
            if protected:
                threshold = max(threshold, (2 * n + 2) // 3)
            required[group] = threshold
        counts = {group: support[group] for group in sizes}
        return Tally(
            proposal=subject,
            sizes=sizes,
            counts=counts,
            required=required,
            passed=all(counts[g] >= required[g] for g in required),
        )

    def _elect(self, tallies: tuple[Tally, ...]) -> tuple[str | None, str]:
        # 先比较支持率最低的一组，再比较各组等权平均。同分维持现状。
        sizes = self.groups
        scores = {}
        for t in tallies:
            if t.passed:
                rates = [Fraction(t.counts[g], n) for g, n in sizes.items()]
                scores[t.proposal] = min(rates), sum(rates)
        if not scores:
            return None, "no_consensus"
        best = max(scores.values())
        tied = [p for p, score in scores.items() if score == best]
        return (tied[0], "selected") if len(tied) == 1 else (None, "tie")

    def _move(self, phase: Phase) -> None:
        self.ballots.clear()
        self.preferences.clear()
        self.phase = phase
        self.elapsed = 0
        if phase == "draft":
            self.cycle += 1
            self.finalist = None

    def _log(self, outcome: str, **kwargs) -> None:
        self.events.append(
            Event(period=self.period, cycle=self.cycle, phase=self.phase, outcome=outcome, **kwargs)
        )

    def close_period(self, period: int, comparison: Comparison | None = None) -> None:
        """Advance only after a period closes. No caller can nominate a winner here."""
        if period != self.period + 1:
            raise ValueError("Periods must be consecutive")
        if self.phase == "trial":
            if comparison is None or comparison.period != period:
                raise ValueError("A shadow trial requires a paired comparison")
        elif comparison is not None:
            raise ValueError("Trial is inactive")
        self.period = period
        self.elapsed += 1
        if comparison is not None:
            violation = comparison.violation(self.active.policy.procedure)
            self._log(violation or "compared", proposal=self.finalist, comparison=comparison)
            if violation:
                self._move("draft")
                return
        if self.remaining > 0:
            return
        if self.phase == "draft":
            self._synthesize()
            if self.candidates:
                self._log("sealed")
                self._move("vote")
            else:
                self._log("no_proposal")
                self._move("draft")
        elif self.phase == "vote":
            tallies = tuple(self.tally(p) for p in self.candidates)
            self.finalist, reason = self._elect(tallies)
            self._log(reason, proposal=self.finalist, tallies=tallies)
            self._move("trial" if self.finalist else "draft")
        elif self.phase == "trial":
            evidence = any(
                e.cycle == self.cycle
                and e.comparison
                and (e.comparison.baseline.assigned or e.comparison.proposed.assigned)
                for e in self.events
            )
            self._log("review" if evidence else "no_evidence", proposal=self.finalist)
            self._move("confirm" if evidence else "draft")
        else:
            p = self.proposals[self.finalist]
            tally = self.tally(p)
            if tally.passed:
                self.versions.append(
                    Version(version=len(self.versions), effective=period + 1, proposal=p.id, policy=p.policy)
                )
            self._log("adopted" if tally.passed else "not_confirmed", proposal=p.id, tallies=(tally,))
            self._move("draft")

    def probation_baseline(self) -> Version | None:
        """Use the previous safeguards during probation. Restorations end probation."""
        if not self.active.proposal:
            return None
        previous = self.versions[-2]
        age = self.period + 1 - self.active.effective
        return previous if age < previous.policy.procedure.trial_rounds else None

    def restore(self, comparison: Comparison) -> None:
        old = self.probation_baseline()
        if old is None or comparison.period != self.period + 1:
            raise ValueError("Outside the observation window")
        reason = comparison.violation(old.policy.procedure)
        if not reason:
            raise ValueError("Restoration criteria not met")
        self.period += 1
        self._log(f"restored_{reason}", proposal=self.active.proposal, comparison=comparison)
        self.versions.append(
            Version(
                version=len(self.versions), effective=self.period, policy=old.policy, restored=old.version
            )
        )
        self._move("draft")

    def public(self, member: str | None = None) -> dict:
        """Reveal aggregated closed tallies and the current member's own open ballot."""
        return {
            "period": self.period,
            "cycle": self.cycle,
            "phase": self.phase,
            "remaining": self.remaining,
            "groups": self.groups,
            "finalist": self.finalist,
            "versions": [v.model_dump() for v in self.versions],
            "proposals": [p.model_dump() for p in self.proposals.values()],
            "comments": [c.model_dump() for c in self.comments],
            "events": [e.model_dump() for e in self.events],
            "preference_counts": dict(Counter(self.seats[m] for m in self.preferences)),
            "my_preference": self.preferences[member].model_dump() if member in self.preferences else None,
            "my_ballot": self.ballots.get(member) if member in self.seats else None,
        }
