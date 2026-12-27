"""Translate model choices into orders using the engine's sealed prices and rules."""

from __future__ import annotations

from dataclasses import dataclass

from .allocation import Assignment, Intake, Kit, feasible_edges, verify, winners
from .incentives import Rules
from .llm import Planner, Proposal, Unavailable
from .market import procure
from .policy import Rulebook
from .rounds import Balance, Plan, allocate, inventory


class Rejected(Exception):
    """A proposed dispatch failed a local check."""


@dataclass(frozen=True)
class Delegation:
    donated: Intake
    offers: tuple[Kit, ...]
    proposal: Proposal
    max_score_gap: int

    def resolve(
        self, before: Balance, rules: Rules, lottery: list[str], policy: Rulebook
    ) -> tuple[Intake, Plan]:
        """Rebuild the reference and the proposed batch without calling the provider."""
        original, _ = procure(before, self.donated, self.offers, rules, lottery, policy)
        reference = allocate(before, original, rules, lottery, policy)
        orders = self.proposal.orders
        if not reference.contract or len(orders) != len(reference.orders):
            raise Rejected("dispatch_count")
        selected = {order.household: order.kit for order in orders}
        kits = set(selected.values())
        if len(selected) != len(orders) or len(kits) != len(orders):
            raise Rejected("duplicate_assignment")

        needs, _ = verify(self.donated)
        stock, _ = inventory(before, self.donated)
        market = {kit.id: kit for kit in self.offers}
        possible = feasible_edges(needs, stock | market, rules.max_distance_m)
        if any(kit not in possible.get(h, {}) for h, kit in selected.items()):
            raise Rejected("ineligible_match")
        previous = {o.household for o in reference.orders}
        urgent = {e.household for e in reference.queue if e.critical}
        if len(urgent.intersection(selected)) < len(urgent & previous):
            raise Rejected("urgent_coverage")
        removed = [
            e.score for e in reference.queue if e.household in previous and e.household not in selected
        ]
        added = [e.score for e in reference.queue if e.household in selected and e.household not in previous]
        if not 0 <= self.max_score_gap <= 100 or any(
            old - new > self.max_score_gap + 1e-9 for old, new in zip(removed, added, strict=True)
        ):
            raise Rejected("priority_gap")

        purchases = tuple(k for k in self.offers if k.id in kits)
        cost = sum(k.purchase_price for k in purchases)
        budget = before.available + self.donated.grant - cost
        if budget < reference.contract.reserve:
            raise Rejected("purchase_budget")
        batch = self.donated.model_copy(update={"arrivals": self.donated.arrivals + purchases})
        available, _ = inventory(before, batch)
        edges = feasible_edges(needs, available, rules.max_distance_m)
        # Keep canonical queue order so a permutation cannot change audit sampling.
        assignments = []
        queue = []
        for entry in reference.queue:
            h = entry.household
            if h in selected:
                kit = selected[h]
                assignments.append(Assignment(household=h, kit=kit, distance_m=edges[h][kit]))
                decision = "assigned"
            else:
                decision = "model_deferred" if possible[h] else entry.decision
            queue.append(entry.model_copy(update={"decision": decision}))
        plan = reference.model_copy(
            update={
                "orders": tuple(assignments),
                "queue": tuple(queue),
                "budget": budget,
                "procurement": cost,
                "max_matching": len(winners(list(needs), edges)),
            }
        )
        return batch, plan


def choose_dispatch(
    planner: Planner,
    before: Balance,
    donated: Intake,
    offers: tuple[Kit, ...],
    rules: Rules,
    lottery: list[str],
    policy: Rulebook,
    reference_batch: Intake,
    case_details: dict,
    max_score_gap: int,
    protected: bool,
) -> tuple[Intake, Delegation | None, dict]:
    """Ask once per eligible day. Invalid responses leave the full reference batch intact."""
    reference = allocate(before, reference_batch, rules, lottery, policy)
    original = {o.household: o.kit for o in reference.orders}
    record = {"source": "rules", "reference": original, "reference_cost": reference.procurement}
    if protected or not reference.orders:
        record["reason"] = "governance_review" if protected else "no_dispatch"
        return reference_batch, None, record

    needs, _ = verify(donated)
    stock, _ = inventory(before, donated)
    all_kits = stock | {k.id: k for k in offers}
    edges = feasible_edges(needs, all_kits, rules.max_distance_m)
    payload = {
        "day": donated.period,
        "priorities": policy.priorities.model_dump(),
        "max_score_gap": max_score_gap,
        "required_orders": len(original),
        "minimum_urgent": sum(needs[h].critical for h in original),
        "purchase_budget": before.available + donated.grant - reference.contract.reserve,
        "reference": original,
        "households": [
            {
                "id": e.household,
                "score": round(e.score, 8),
                "urgent": e.critical,
                "wait": e.waiting,
                "need": needs[e.household].acceptable,
                "kits": list(edges[e.household]),
                **case_details[e.household],
            }
            for e in reference.queue
        ],
        "kits": {
            i: {"category": k.category, "last_day": k.through, "price": k.purchase_price}
            for i, k in all_kits.items()
        },
    }
    try:
        proposal = planner.propose(payload)
        instruction = Delegation(donated, offers, proposal, max_score_gap)
        batch, plan = instruction.resolve(before, rules, lottery, policy)
    except (Unavailable, Rejected) as error:
        record["reason"] = str(error)
        return reference_batch, None, record
    chosen = {o.household: o.kit for o in plan.orders}
    record.update(
        source="llm",
        reason="accepted",
        explanation=proposal.explanation,
        changed=chosen != original,
        replaced=len(original.keys() - chosen.keys()),
    )
    return batch, instruction, record
