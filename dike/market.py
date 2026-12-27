"""Reserve fulfillment costs before purchasing missing goods from the common fund."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from .allocation import MAX_BATCH, Intake, Kit, feasible_edges, verify, winners
from .incentives import Contract, Rules, minimum_contract
from .policy import Rulebook
from .rounds import Balance, allocate, inventory


@dataclass(frozen=True)
class PurchasePlan:
    households: tuple[str, ...]
    buy: tuple[str, ...]
    terms: Contract | None
    max_with_market: int
    # 多服务一户至少还缺多少资金。物资或核查能力已到上限时为空。
    extra_for_next: int | None


def select(
    order: list[str],
    costs: dict[str, dict[str, int]],
    rules: Rules,
    audit_floor: int,
    cash: int,
    *,
    protected: int = 0,
) -> PurchasePlan:
    """Maximize volume subject to serving a feasible protected prefix, then priority and cost."""
    labels = sorted({kit for options in costs.values() for kit in options})
    prices = np.array([[costs[h].get(k, np.inf) for k in labels] for h in order], dtype=float)
    maximum = len(winners(order, costs))
    if not 0 <= protected <= maximum:
        raise ValueError("Invalid protected prefix")
    if not maximum:
        return PurchasePlan((), (), None, 0, None)

    def cheapest(indices: list[int], n: int, locked: int) -> tuple[int, tuple[str, ...]] | None:
        if len(indices) < n or locked > n:
            return None
        dummy = np.full((len(indices), len(indices) - n), -1.0)
        dummy[:locked] = np.inf
        matrix = np.column_stack((prices[indices], dummy))
        try:
            rows, cols = linear_sum_assignment(matrix)
        except ValueError:  # 锁定的家庭无法全部获配
            return None
        actual = cols < len(labels)
        if int(actual.sum()) != n:
            raise ArithmeticError("Incorrect number of items in procurement solution")
        cost = int(matrix[rows[actual], cols[actual]].sum())
        buy = tuple(labels[j] for i, j in zip(rows, cols) if matrix[i, j] > 0)
        return cost, buy

    indices = list(range(len(order)))
    deficit = {}
    for n in range(maximum, max(protected, 1) - 1, -1):
        terms = minimum_contract(rules, n, audit_floor=audit_floor)
        if terms is None:
            continue
        floor = cheapest(indices, n, protected)
        if floor is None:
            if protected:
                raise ValueError("Protected households cannot be matched")
            raise ArithmeticError("Matching and purchase constraints disagree")
        if floor[0] + terms.reserve > cash:
            deficit[n] = floor[0] + terms.reserve - cash
            continue
        chosen = []
        budget = cash - terms.reserve
        for i in indices:
            # 被跳过的高顺位者不再回到候选池，之前选定的家庭不得被换出。
            trial = cheapest(chosen + indices[i:], n, len(chosen) + 1)
            if trial and trial[0] <= budget:
                chosen.append(i)
                if len(chosen) == n:
                    return PurchasePlan(
                        tuple(order[j] for j in chosen), trial[1], terms, maximum, deficit.get(n + 1)
                    )
        raise ArithmeticError("Unable to complete a feasible batch")
    if protected:
        raise ValueError("Protected households cannot be funded")
    return PurchasePlan((), (), None, maximum, deficit.get(1))


def procure(
    before: Balance,
    donated: Intake,
    offers: tuple[Kit, ...],
    rules: Rules,
    lottery: list[str],
    policy: Rulebook,
) -> tuple[Intake, PurchasePlan]:
    """Buy only selected items after reserving fulfillment costs. The office recalculates the assignment."""
    if any(k.purchase_price for k in donated.arrivals):
        raise ValueError("Donated goods must be free")
    stock, _ = inventory(before, donated)
    needs, _ = verify(donated)
    order = [e.household for e in allocate(before, donated, rules, lottery, policy).queue]
    market = {k.id: k for k in offers}
    if (
        len(market) != len(offers)
        or set(market) & (before.received | stock.keys())
        or len(stock) + len(offers) > MAX_BATCH
        or any(k.purchase_price <= 0 or k.through < donated.period for k in offers)
    ):
        raise ValueError("Invalid quote, duplicate, expiry, price or capacity")
    edges = feasible_edges(needs, stock | market, rules.max_distance_m)
    costs = {
        h: {i: market[i].purchase_price if i in market else 0 for i in options}
        for h, options in edges.items()
    }
    selection = select(order, costs, rules, policy.audit_floor, before.available + donated.grant)
    purchased = tuple(market[i] for i in selection.buy)
    return donated.model_copy(update={"arrivals": donated.arrivals + purchased}), selection
