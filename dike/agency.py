"""Private, role-specific records for fictional assisted intake.

The desk models a trusted independent read-back and a stable local case key.
Neither identity, channel nor history is sent to application review or dispatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from .allocation import Key
from .claims import Dossier
from .policy import Article, CarePolicy

Role = Literal["applicant", "helper"]
Channel = Literal["online", "phone", "paper", "visit"]
Action = tuple[str, Role]  # case, role
Account = tuple[str, Role]  # person, role


class Filing(Article):
    """One confirmed episode. A helper may transcribe, never change payee or destination."""

    case: Key
    period: int = Field(ge=1)
    applicant: Key
    helper: Key | None = None
    channel: Channel
    witness: Key | None = None

    @model_validator(mode="after")
    def consent(self) -> Filing:
        if self.helper == self.applicant:
            raise ValueError("Use direct intake for your own application")
        if self.helper or self.channel != "online":
            if not self.witness or self.witness in (self.applicant, self.helper):
                raise ValueError("Assisted intake needs an independent confirmation of consent")
        elif self.witness:
            raise ValueError("Direct online intake has no witness")
        return self

    def account(self, role: Role) -> Account:
        if role == "applicant":
            return self.applicant, role
        if role == "helper" and self.helper:
            return self.helper, role
        raise ValueError("Role absent from filing")

    @property
    def participants(self) -> set[str]:
        return {p for p in (self.applicant, self.helper, self.witness) if p}


@dataclass(frozen=True)
class Episode:
    applicant: str
    day: int
    item: str
    site: str
    receipt: Filing | None = None
    statement: str | None = None


class Desk:
    """Referrals trigger outreach only. Read back the statement to the person before use."""

    def __init__(self):
        self._cases: dict[str, Episode] = {}
        self._keys: dict[tuple[str, int, str], str] = {}

    def refer(self, case: Dossier, applicant: str) -> str:
        # Simulator assumption: one episode per person, intake day and item, across channels.
        key = applicant, case.day, case.item
        if case.id in self._cases and self._keys.get(key) != case.id:
            raise ValueError("Conflicting episode")
        if key not in self._keys:
            self._keys[key] = case.id
            self._cases[case.id] = Episode(*key, case.site)
        return self._keys[key]

    @property
    def outreach(self) -> list[str]:
        return [key for key, e in self._cases.items() if not e.receipt]

    def confirm(self, case: Dossier, filing: Filing) -> None:
        """Fresh first-person confirmation can also replace or remove the helper."""
        episode = self._cases[case.id]
        if (
            filing.case != case.id
            or episode.applicant != filing.applicant
            or episode.day != case.day
            or filing.period != episode.day
            or episode.item != case.item
            or episode.site != case.site
        ):
            raise ValueError("Keep the original person, item and queue date")
        self._cases[case.id] = Episode(
            episode.applicant, episode.day, episode.item, episode.site, filing, case.public()["statement"]
        )

    def packet(self, case: Dossier, *, followup: bool = False) -> dict:
        episode = self._cases[case.id]
        form = case.public(followup=followup)
        if (
            not episode.receipt
            or episode.statement != form["statement"]
            or episode.day != case.day
            or episode.site != case.site
            or episode.item != case.item
        ):
            raise ValueError("A new independent read-back is needed")
        return form

    def filing(self, case_id: str) -> Filing:
        receipt = self._cases[case_id].receipt
        if not receipt:
            raise ValueError("Pending outreach")
        return receipt


class Observation(Article):
    """Evidence about one person's own act. The need decision is never an observation."""

    case: Key
    role: Role
    subject: Key
    observer: Key
    origin: Key
    result: Literal["accurate", "corrected", "disclosed_uncertainty", "unresolved", "deliberate"]

    def validate_for(self, filing: Filing, role: Role) -> None:
        if self.case != filing.case or (self.subject, self.role) != filing.account(role):
            raise ValueError("Evidence cannot be applied to another case, person or role")
        if self.observer in filing.participants or self.origin in filing.participants:
            raise ValueError("Interested parties cannot certify their own application")


@dataclass(frozen=True)
class Standing:
    periods: int
    recognized: bool
    extra_check: bool


@dataclass(frozen=True)
class Finding:
    filing: Filing
    observations: tuple[Observation, ...]
    verdict: Literal["thanks", "unresolved", "followup"]
    expires: int  # last period of enhanced verification
    reviewed: bool


class Ledger:
    """Private acknowledgements and reversible checks, with a separate history per role."""

    def __init__(self, policy: CarePolicy):
        self.policy = policy
        self._findings: dict[Action, Finding] = {}
        self._history: dict[Account, list[Action]] = {}
        self._appeals: dict[Action, Literal["pending", "cleared", "upheld"]] = {}

    def record(
        self,
        filing: Filing,
        role: Role,
        observations: tuple[Observation, ...],
        *,
        confirmation: Observation | None = None,
    ) -> Finding:
        key = filing.case, role
        account = filing.account(role)
        if key in self._findings:
            raise ValueError("Only one finding per application and role")
        for observation in observations:
            observation.validate_for(filing, role)
        favorable = [
            o for o in observations if o.result in ("accurate", "corrected", "disclosed_uncertainty")
        ]
        adverse = [o for o in observations if o.result == "deliberate"]
        corroborated = any(
            {a.observer, a.origin}.isdisjoint((b.observer, b.origin)) for a in adverse for b in adverse
        )
        reviewed = False
        if favorable and not adverse:
            verdict = "thanks"
        elif corroborated and not favorable:
            verdict = "followup"
            if self.policy.auto_review:
                verdict = "unresolved"
                if confirmation:
                    confirmation.validate_for(filing, role)
                    prior = {value for o in observations for value in (o.observer, o.origin)}
                    if confirmation.observer in prior or confirmation.origin in prior:
                        raise ValueError("Automatic review requires fresh evidence")
                    reviewed = True
                    observations += (confirmation,)
                    if confirmation.result == "deliberate":
                        verdict = "followup"
        else:
            verdict = "unresolved"
        finding = Finding(
            filing, observations, verdict, filing.period + self.policy.followup_periods, reviewed
        )
        self._findings[key] = finding
        self._history.setdefault(account, []).append(key)
        return finding

    def contest(self, action: Action, person: str, channel: Channel) -> None:
        finding = self._findings[action]
        if channel not in ("online", "phone", "paper", "visit"):
            raise ValueError("Unknown channel")
        if finding.filing.account(action[1])[0] != person:
            raise ValueError("Only the affected person may contest a finding")
        if finding.verdict != "followup" or action in self._appeals:
            raise ValueError("No open finding to contest")
        self._appeals[action] = "pending"

    def resolve(self, action: Action, review: Observation) -> None:
        if self._appeals.get(action) != "pending":
            raise ValueError("No pending appeal")
        finding = self._findings[action]
        review.validate_for(finding.filing, action[1])
        conflict = finding.filing.participants | {
            value for o in finding.observations for value in (o.observer, o.origin)
        }
        if review.observer in conflict or review.origin in conflict:
            raise ValueError("Appeal requires a fresh reviewer and independent evidence")
        # If unresolved there is no basis to reinstate enhanced checks.
        self._appeals[action] = "upheld" if review.result == "deliberate" else "cleared"

    def standing(self, account: Account, period: int) -> Standing:
        """Read at the start of a period. No within-period feedback or retroactive extension."""
        days = set()
        extra = False
        for action in self._history.get(account, ()):
            finding = self._findings[action]
            t = finding.filing.period
            if t >= period:
                continue
            if finding.verdict == "thanks" and t >= period - self.policy.recognition_window:
                days.add(t)
            if finding.verdict == "followup" and period <= finding.expires:
                extra |= self._appeals.get(action) not in ("pending", "cleared")
        return Standing(len(days), len(days) >= self.policy.recognition_periods, extra)


def sample_checks(
    draw: list[Action],
    flagged: set[Action],
    capacity: int,
    policy: CarePolicy,
    *,
    period: int = 1,
    shared: bool = False,
) -> list[Action]:
    """Protect each role's inspection opportunities before prioritizing individual checks."""
    if not 0 <= capacity <= len(draw) or len(set(draw)) != len(draw) or period < 1:
        raise ValueError("Invalid inspection lottery")

    def select(pool: list[Action], slots: int) -> list[Action]:
        floor = (slots * policy.random_share + 99) // 100
        rest = sorted(pool[floor:], key=lambda action: action not in flagged)
        return pool[:floor] + rest[: slots - floor]

    if shared:
        return select(draw, capacity)
    people = [x for x in draw if x[1] == "applicant"]
    helpers = [x for x in draw if x[1] == "helper"]
    if len(people) + len(helpers) != len(draw):
        raise ValueError("Unknown role in inspection draw")
    # Alternate fractional slots across periods. Only a shortage of actual files transfers capacity.
    share = capacity * policy.applicant_share
    requested = period * share // 100 - (period - 1) * share // 100
    slots = min(len(people), max(capacity - len(helpers), requested))
    return select(people, slots) + select(helpers, capacity - slots)
