"""Conservative per-order payoffs, integer budgets and feasibility constraints."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Rules(BaseModel):
    """Common cost bounds in simulated credits. Recipients pay nothing."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    min_fee: int = Field(8, ge=1, le=10_000)
    max_fee: int = Field(18, ge=1, le=10_000)
    delivery_cost: int = Field(3, ge=0, le=10_000)
    diversion_gain: int = Field(2, ge=0, le=10_000)
    outside_option: int = Field(0, ge=0, le=10_000)
    margin: int = Field(1, ge=1, le=10_000)
    audit_cost: int = Field(20, ge=0, le=10_000)
    detection_pct: int = Field(85, ge=0, le=100)
    false_alarm_pct: int = Field(5, ge=0, le=100)
    proof_loss_pct: int = Field(0, ge=0, le=100)
    audit_capacity: int = Field(20, ge=0, le=100)
    max_distance_m: int = Field(20_000, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def fee_range(self) -> "Rules":
        if self.min_fee > self.max_fee:
            raise ValueError("min_fee exceeds max_fee")
        return self


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True)
    orders: int
    audits: int
    fee: int
    reserve: int
    audit_rate: float
    honest: float
    divert: float
    silent: float
    outside: float
    advantage: float
    best_response: str
    safe: bool


def evaluate(rules: Rules, orders: int, audits: int, fee: int) -> Contract:
    """Include receipt loss for honest delivery and allow forged receipts for diversion."""
    if orders < 1 or not 0 <= audits <= orders or fee < 0:
        raise ValueError("invalid contract")
    scale = 10000 * orders
    retained = (100 - rules.proof_loss_pct) * (100 * orders - audits * rules.false_alarm_pct)
    payoffs = {
        "deliver": retained * fee - scale * rules.delivery_cost,
        "divert": (scale - 100 * audits * rules.detection_pct) * fee + scale * rules.diversion_gain,
        "silent": scale * rules.diversion_gain,
        "decline": scale * rules.outside_option,
    }
    advantage = payoffs["deliver"] - max(v for k, v in payoffs.items() if k != "deliver")
    best = max(payoffs.values())
    responses = [k for k, v in payoffs.items() if v == best]
    return Contract(
        orders=orders,
        audits=audits,
        fee=fee,
        reserve=orders * fee + audits * rules.audit_cost,
        audit_rate=audits / orders,
        honest=payoffs["deliver"] / scale,
        divert=payoffs["divert"] / scale,
        silent=payoffs["silent"] / scale,
        outside=rules.outside_option,
        advantage=advantage / scale,
        best_response=responses[0] if len(responses) == 1 else "tie",
        safe=advantage >= rules.margin * scale,
    )


def _ceil(x: int, y: int) -> int:
    return (x + y - 1) // y


def minimum_contract(rules: Rules, orders: int, *, audit_floor: int = 0) -> Contract | None:
    """For each audit count find the smallest feasible integer delivery fee."""
    if orders <= 0 or rules.detection_pct <= rules.false_alarm_pct:
        return None
    best = None
    scale = 10000 * orders
    start = max(1, _ceil(orders * audit_floor, 100))
    for k in range(start, min(rules.audit_capacity, orders) + 1):
        retained = (100 - rules.proof_loss_pct) * (100 * orders - k * rules.false_alarm_pct)
        detect = retained - (scale - 100 * k * rules.detection_pct)
        if detect <= 0:
            continue
        # 不报且转移的收益至多为 g，不高于谎报且转移的收益。
        fee = max(
            rules.min_fee,
            _ceil(scale * (rules.delivery_cost + rules.diversion_gain + rules.margin), detect),
            _ceil(scale * (rules.delivery_cost + rules.outside_option + rules.margin), retained),
        )
        if fee > rules.max_fee:
            continue
        # 同成本时优先少占现场核查名额。
        option = (orders * fee + k * rules.audit_cost, k, fee)
        if best is None or option < best:
            best = option
    if best is None:
        return None
    _, audits, fee = best
    contract = evaluate(rules, orders, audits, fee)
    if not contract.safe:
        raise ArithmeticError("failed to reproduce incentive constraints")
    return contract


def choose_contract(
    rules: Rules,
    maximum: int,
    budget: int,
    *,
    audit_floor: int = 0,
) -> tuple[Contract | None, str]:
    """Maximize compliant volume before minimizing total reserved funds."""
    if not maximum:
        return None, "no_match"
    feasible = False
    for n in range(maximum, 0, -1):
        plan = minimum_contract(rules, n, audit_floor=audit_floor)
        if plan is None:
            continue
        feasible = True
        if plan.reserve <= budget:
            return plan, "funded"
    return None, "budget" if feasible else "no_safe_contract"
