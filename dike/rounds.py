"""One batch. Seal delivery receipts before selecting the audit sample."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Literal, Protocol

from pydantic import Field, model_validator

from .allocation import (
    MAX_BATCH,
    Assignment,
    Intake,
    Key,
    Kit,
    Record,
    feasible_edges,
    priority_order,
    route,
    verify,
    winners,
)
from .incentives import Contract, Rules, choose_contract
from .policy import Rulebook


class PriorDispatch(Record):
    """Previous round lookup. Two independent findings can restore waiting credit."""

    household: Key
    kit: Key
    waiting: int = Field(ge=0, strict=True)
    credited: bool = Field(strict=True)


class Balance(Record):
    """Carry reconciled balances forward. Never issue an unconfirmed shipment twice."""

    period: int = Field(0, ge=0, strict=True)
    stock: tuple[Kit, ...] = ()
    received: frozenset[Key] = frozenset()
    expired: int = Field(0, ge=0, strict=True)
    issued: int = Field(0, ge=0, strict=True)
    credited: int = Field(0, ge=0, strict=True)
    overturned: int = Field(0, ge=0, strict=True)
    previous: tuple[PriorDispatch, ...] = Field(default=(), max_length=MAX_BATCH)
    funding: int = Field(0, ge=0, strict=True)
    purchases: int = Field(0, ge=0, strict=True)
    fees: int = Field(0, ge=0, strict=True)
    checks: int = Field(0, ge=0, strict=True)
    waiting: tuple[tuple[Key, int], ...] = ()

    @property
    def available(self) -> int:
        return self.funding - self.purchases - self.fees - self.checks

    @model_validator(mode="after")
    def reconciled(self) -> "Balance":
        ids = {k.id for k in self.stock}
        if len(ids) != len(self.stock) or not ids <= self.received:
            raise ValueError("unregistered or duplicated stock")
        if len(self.received) != len(ids) + self.expired + self.issued or self.credited > self.issued:
            raise ValueError("kit balance does not reconcile")
        if self.available < 0:
            raise ValueError("overdrawn operating budget")
        kits = {d.kit for d in self.previous}
        families = {d.household for d in self.previous}
        if (
            len(kits) != len(self.previous)
            or len(families) != len(self.previous)
            or not kits <= self.received - ids
            or families.intersection(dict(self.waiting))
            or any(d.waiting >= self.period for d in self.previous)
            or self.overturned + sum(d.credited for d in self.previous) > self.credited
        ):
            raise ValueError("invalid post-delivery review index")
        if len(dict(self.waiting)) != len(self.waiting) or any(
            not 1 <= n <= self.period for _, n in self.waiting
        ):
            raise ValueError("invalid waiting history")
        return self


class QueueEntry(Record):
    household: Key
    waiting: int
    critical: bool
    poverty_score: float
    rank: int
    score: float
    decision: str


class ReviewSummary(Record):
    reviewed: int
    undelivered: int
    restored: int
    previously_credited: int


def _review(before: Balance, batch: Intake, eligible: set[str]) -> tuple[dict[str, int], ReviewSummary]:
    previous = {(d.household, d.kit): d for d in before.previous}
    evidence = defaultdict(lambda: defaultdict(set))
    for report in batch.reviews:
        key = (report.household, report.kit)
        if report.period == before.period and key in previous:
            evidence[key][report.source].add(report.delivered)
    waiting = dict(before.waiting)
    undelivered = restored = reversed_credit = 0
    for key, sources in evidence.items():
        if sum(replies == {False} for replies in sources.values()) < 2:
            continue
        d = previous[key]
        undelivered += 1
        reversed_credit += d.credited
        if d.household in eligible:
            waiting[d.household] = d.waiting + 1
            restored += 1
    return waiting, ReviewSummary(
        reviewed=len(evidence),
        undelivered=undelivered,
        restored=restored,
        previously_credited=reversed_credit,
    )


class Plan(Record):
    period: int
    budget: int
    procurement: int
    contract: Contract | None
    orders: tuple[Assignment, ...]
    queue: tuple[QueueEntry, ...]
    held: tuple[tuple[Key, str], ...]
    duplicates: int
    review: ReviewSummary
    max_matching: int
    reason: str


class Receipt(Record):
    """Combine sender and recipient evidence for the same order."""

    period: int = Field(ge=1, strict=True)
    kit: Key
    household: Key
    carrier: bool = Field(strict=True)
    recipient: bool = Field(strict=True)


class Inspection(Record):
    """A final audit finding. Conflicts require independent resolution."""

    period: int = Field(ge=1, strict=True)
    kit: Key
    passed: bool = Field(strict=True)


class EvidenceChannel(Protocol):
    """External implementations must authenticate and isolate receipt and audit sources."""

    def receipts(
        self, period: int, orders: tuple[Assignment, ...], terms: Contract
    ) -> tuple[Receipt, ...]: ...

    def inspect(self, period: int, sample: tuple[Assignment, ...]) -> tuple[Inspection, ...]: ...


class Delivery(Record):
    order: Assignment
    sampled: bool
    status: Literal["checked", "receipted", "no_receipt", "failed_check", "missing_check"]

    @property
    def payable(self) -> bool:
        return self.status in ("checked", "receipted")


class Result(Record):
    plan: Plan
    deliveries: tuple[Delivery, ...]
    expired: tuple[Key, ...]
    balance: Balance
    fee_paid: int
    audit_spend: int
    released: int

    def public(self) -> dict:
        """Aggregate outcomes without household IDs, exact locations or individual receipts."""
        counts = Counter(d.status for d in self.deliveries)
        critical = {e.household for e in self.plan.queue if e.critical}
        credited = {d.order.household for d in self.deliveries if d.payable}
        return {
            "period": self.plan.period,
            "eligible": len(self.plan.queue),
            "held": len(self.plan.held),
            "critical": len(critical),
            "critical_credited": len(critical & credited),
            "issued": len(self.deliveries),
            "credited": len(credited),
            "checked": counts["checked"],
            "exceptions": len(self.deliveries) - len(credited),
            "review": self.plan.review.model_dump(),
            "net_credited_to_date": self.balance.credited - self.balance.overturned,
            "statuses": dict(counts),
            "unassigned": len(self.plan.queue) - len(self.deliveries),
            "max_wait": max(dict(self.balance.waiting).values(), default=0),
            "expired": len(self.expired),
            "stock": len(self.balance.stock),
            "budget": self.plan.budget,
            "procurement": self.plan.procurement,
            "fees": self.fee_paid,
            "audit_spend": self.audit_spend,
            "released": self.released,
            "available": self.balance.available,
            "reason": self.plan.reason,
            "contract": self.plan.contract.model_dump() if self.plan.contract else None,
        }


def inventory(before: Balance, batch: Intake) -> tuple[dict[str, Kit], tuple[str, ...]]:
    if batch.period != before.period + 1:
        raise ValueError("non-consecutive period or replay")
    if any(k.id in before.received for k in batch.arrivals):
        raise ValueError("kit already received")
    all_kits = before.stock + batch.arrivals
    active = {k.id: k for k in all_kits if k.through >= batch.period}
    if len(active) > MAX_BATCH:
        raise ValueError("active stock exceeds batch capacity")
    return active, tuple(sorted(k.id for k in all_kits if k.through < batch.period))


def allocate(
    before: Balance,
    batch: Intake,
    rules: Rules,
    lottery: list[str],
    policy: Rulebook,
) -> Plan:
    needs, decisions = verify(batch)
    stock, _ = inventory(before, batch)
    waiting, review = _review(before, batch, set(needs))
    order = priority_order(needs, waiting, lottery, policy.priorities)
    edges = feasible_edges(needs, stock, rules.max_distance_m)
    possible = winners(order, edges)
    procurement = sum(k.purchase_price for k in batch.arrivals)
    budget = before.available + batch.grant - procurement
    if budget < 0:
        raise ValueError("The purchase would exceed available funds")
    terms, reason = choose_contract(rules, len(possible), budget, audit_floor=policy.audit_floor)
    selected = possible[: terms.orders] if terms else []
    orders = route(selected, stock, edges)
    queue = []
    for rank, h in enumerate(order, 1):
        if h in selected:
            decision = "assigned"
        elif not edges[h]:
            decision = (
                "out_of_range"
                if any(k.category in needs[h].acceptable for k in stock.values())
                else "no_stock"
            )
        elif h not in possible:
            decision = "priority"
        else:
            decision = "capacity" if terms else reason
        score = policy.priorities.score(
            needs[h].critical, needs[h].poverty_score, waiting.get(h, 0), lottery.index(h), len(lottery)
        )
        queue.append(
            QueueEntry(
                household=h,
                waiting=waiting.get(h, 0),
                critical=needs[h].critical,
                score=float(score),
                poverty_score=needs[h].poverty_score,
                rank=rank,
                decision=decision,
            )
        )
    return Plan(
        period=batch.period,
        budget=budget,
        procurement=procurement,
        contract=terms,
        orders=tuple(orders),
        queue=tuple(queue),
        held=tuple((h, d) for h, d in decisions.items() if h not in needs),
        duplicates=len(batch.requests) - len(decisions),
        review=review,
        max_matching=len(possible),
        reason=reason,
    )


def confirmed(plan: Plan, receipts: tuple[Receipt, ...]) -> frozenset[str]:
    """Ignore missing, mismatched, negative or contradictory receipts. Count duplicates once."""
    owner = {a.kit: a.household for a in plan.orders}
    positive, disputed = set(), set()
    for r in receipts:
        if r.period != plan.period or owner.get(r.kit) != r.household:
            continue
        (positive if r.carrier and r.recipient else disputed).add(r.kit)
    return frozenset(positive - disputed)


def settle(
    before: Balance,
    batch: Intake,
    rules: Rules,
    plan: Plan,
    acknowledged: frozenset[str],
    sample: tuple[Assignment, ...],
    checks: tuple[Inspection, ...],
) -> Result:
    stock, expired = inventory(before, batch)
    terms = plan.contract
    sampled = {x.kit for x in sample}
    if (
        len(sampled) != len(sample)
        or len(sample) != (terms.audits if terms else 0)
        or not set(sample) <= set(plan.orders)
    ):
        raise ValueError("invalid audit draw")
    passed = {c.kit for c in checks if c.period == batch.period and c.passed}
    failed = {c.kit for c in checks if c.period == batch.period and not c.passed}
    deliveries = []
    for a in plan.orders:
        if a.kit not in acknowledged:
            status = "no_receipt"
        elif a.kit not in sampled:
            status = "receipted"
        elif a.kit in failed:
            status = "failed_check"
        elif a.kit not in passed:
            status = "missing_check"
        else:
            status = "checked"
        deliveries.append(Delivery(order=a, sampled=a.kit in sampled, status=status))
        del stock[a.kit]
    credited = sum(d.payable for d in deliveries)
    fee_paid = credited * terms.fee if terms else 0
    # 核查经费按预订的独立核查名额保守计支，不因漏报释放额外派单额度。
    audit_spend = len(sample) * rules.audit_cost
    earlier_wait = {e.household: e.waiting for e in plan.queue}
    balance = Balance(
        period=batch.period,
        stock=tuple(stock[i] for i in sorted(stock)),
        received=before.received | {k.id for k in batch.arrivals},
        expired=before.expired + len(expired),
        issued=before.issued + len(deliveries),
        credited=before.credited + credited,
        overturned=before.overturned + plan.review.previously_credited,
        previous=tuple(
            PriorDispatch(
                household=d.order.household,
                kit=d.order.kit,
                credited=d.payable,
                waiting=earlier_wait[d.order.household],
            )
            for d in deliveries
        ),
        funding=before.funding + batch.grant,
        purchases=before.purchases + plan.procurement,
        fees=before.fees + fee_paid,
        checks=before.checks + audit_spend,
        # 等候只对连续有效且未派单的需求累积。拒绝回执不会换取次轮插队。
        waiting=tuple(sorted((e.household, e.waiting + 1) for e in plan.queue if e.decision != "assigned")),
    )
    return Result(
        plan=plan,
        deliveries=tuple(deliveries),
        expired=expired,
        balance=balance,
        fee_paid=fee_paid,
        audit_spend=audit_spend,
        released=(terms.reserve if terms else 0) - fee_paid - audit_spend,
    )
