"""Simulate the daily organization. Only the simulation observes actual arrivals."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .allocation import DeliveryReview, Finding, Intake, Need, verify
from .council import Council, Version
from .demo import SimulatedEvidence, demo_seats, rehearse_votes, seed_discussion
from .delegation import choose_dispatch
from .incentives import Rules
from .llm import Planner
from .market import procure
from .office import Commons, advance
from .policy import Rulebook
from .scenarios import (
    CATEGORIES,
    SCENARIOS,
    SITES,
    Case,
    Day,
    ExtraGift,
    RunConfig,
    calendar,
)


@dataclass
class Episode:
    case: Case
    received: list[dict] = field(default_factory=list)
    closed: int | None = None

    @property
    def remaining(self):
        items = list(self.case.items)
        for received in self.received:
            items.remove(received["category"])
        return items

    def acceptable(self, flexible: bool):
        items = list(dict.fromkeys(self.remaining))
        return items if flexible else items[:1]

    def public(self):
        c = self.case
        return {
            "id": c.id,
            "household": c.family.id,
            "start": c.day,
            "area": c.family.area,
            "cause": c.cause,
            "poverty": c.family.poverty,
            "urgent_on": c.urgent_on,
            "verified_on": c.verified_on,
            "items": list(c.items),
            "received": self.received,
            "closed": self.closed,
            "remaining": self.remaining,
        }


def _intake(
    day: Day, heads: dict[str, Episode], reviews: tuple[DeliveryReview, ...], flexible: bool
) -> Intake:
    findings = []
    for family, e in sorted(heads.items()):
        case = e.case
        categories = e.acceptable(flexible)
        need = Need(
            site=SITES[case.family.area],
            category=categories[0],
            alternatives=tuple(categories[1:]),
            critical=case.urgent_on <= day.number,
            poverty_score=case.family.poverty,
        )
        findings.append(Finding(household=family, source="registry", need=need))
        if case.verified_on <= day.number:
            findings.append(Finding(household=family, source="outreach", need=need))
    return Intake(
        period=day.number,
        requests=tuple(sorted(heads)),
        findings=tuple(findings),
        arrivals=day.goods,
        grant=day.cash,
        reviews=reviews,
    )


def _heads(pending: dict[str, Episode], day: int) -> dict[str, Episode]:
    """Choose one verified, urgent, then oldest eligible case per household."""
    by_family = defaultdict(list)
    for e in pending.values():
        by_family[e.case.family.id].append(e)
    return {
        h: min(
            entries, key=lambda e: (e.case.verified_on > day, e.case.urgent_on > day, e.case.day, e.case.id)
        )
        for h, entries in by_family.items()
    }


def _categories(seq):
    counts = Counter(seq)
    return {k: counts[k] for k in CATEGORIES}


class Process:
    def __init__(self, cfg: RunConfig, *, planner: Planner | None = None, max_score_gap: int = 0):
        if not 0 <= max_score_gap <= 100:
            raise ValueError("Score gap must be between 0 and 100")
        self.planner = planner
        self.max_score_gap = max_score_gap
        self.config = cfg
        council = Council(seats=demo_seats())
        if cfg.policy is None:
            seed_discussion(council)
        else:
            council.versions = [Version(version=0, effective=1, policy=cfg.policy)]
        self.state = Commons(council=council, rules=Rules(proof_loss_pct=2))
        self.cases: dict[str, Episode] = {}
        self.pending: dict[str, Episode] = {}
        self.ledger: dict[str, dict] = {}
        self.reviews: tuple[DeliveryReview, ...] = ()
        self.rows: list[dict] = []
        self.received = 0
        self.requested = 0
        self.completed = 0

    def step(self, day: Day) -> dict:
        t = day.number
        cfg = self.config
        if t != self.state.balance.period + 1:
            raise ValueError("Simulation days must be consecutive")
        before = self.state.balance
        for case in day.cases:
            self.pending[case.id] = self.cases[case.id] = Episode(case)
            self.requested += len(case.items)
        heads = _heads(self.pending, t)
        donated = _intake(day, heads, self.reviews, cfg.flexible)
        council = self.state.council
        if cfg.policy is None:
            rehearse_votes(council)
        lottery = sorted(verify(donated)[0])
        cfg.random(t, "draw").shuffle(lottery)
        market = day.offers if cfg.allow_buy else ()
        batch, choice = procure(
            before,
            donated,
            market,
            self.state.rules,
            lottery,
            council.active.policy,
        )
        delegation = decision = None
        if self.planner is not None:
            details = {
                h: {"cause": heads[h].case.cause, "units_left": len(heads[h].remaining)} for h in lottery
            }
            batch, delegation, decision = choose_dispatch(
                self.planner,
                before,
                donated,
                market,
                self.state.rules,
                lottery,
                council.active.policy,
                batch,
                details,
                self.max_score_gap,
                council.phase == "trial" or council.probation_baseline() is not None,
            )
        # 欺诈/漏收是额外的压力情景。名单只交给模拟现场，决策器不能事前读取。
        risk = 5 if cfg.scenario == "flood" and 5 <= t <= 9 else 2
        diverted = tuple(
            k.id
            for k in before.stock + batch.arrivals
            if cfg.random(t, "divert/" + k.id).randrange(100) < risk
        )
        channel = SimulatedEvidence(
            self.state.rules, cfg.random(t, "evidence").getrandbits(64), diverted=diverted
        )
        state, result = advance(
            self.state, batch, channel, rehearsal_rng=cfg.random(t, "draw"), delegation=delegation
        )
        plan = result.plan
        after = state.balance
        purchases = choice.buy
        if delegation:
            purchases = tuple(k.id for k in batch.arrivals if k.purchase_price)
            if {o.household: o.kit for o in plan.orders} != {
                o.household: o.kit for o in delegation.proposal.orders
            }:
                raise ArithmeticError("Dispatch differs from validated model choices")
        if (
            (not delegation and tuple(a.household for a in plan.orders) != choice.households)
            or plan.contract != choice.terms
            or not set(purchases) <= {a.kit for a in plan.orders}
        ):
            raise ArithmeticError("Procurement and the independently verified dispatch disagree")
        sources = {i: g for g in day.donations for i in g["kits"]}
        for k in batch.arrivals:
            source = sources.get(k.id)
            self.ledger[k.id] = {
                "id": k.id,
                "day": t,
                "category": k.category,
                "through": k.through,
                "source": source["id"] if source else "market",
                "price": k.purchase_price,
                "donor": source["donor"] if source else None,
                "area": source["area"] if source else "Central",
                "status": "stock",
                "end": None,
                "household": None,
                "case": None,
            }
        for i in result.expired:
            self.ledger[i].update(status="expired", end=t)

        details = {e.household: e for e in plan.queue}
        deliveries = {e.order.household: e for e in result.deliveries}
        reviews = []
        applicants = []
        finished = []
        lost = critical_received = 0
        for h in list(details) + [h for h, _ in plan.held]:
            e = heads[h]
            case = e.case
            q = details.get(h)
            acceptable = e.acceptable(cfg.flexible)
            row = {
                "household": h,
                "case": case.id,
                "category": acceptable[0],
                "acceptable": acceptable,
                "critical": case.urgent_on <= t,
                "waiting": q.waiting if q else None,
                "rank": q.rank if q else None,
                "score": round(q.score, 4) if q else None,
                "decision": q.decision if q else "needs_evidence",
                "kit": None,
                "status": None,
                "delivered": False,
                "checked": False,
                "distance_m": None,
                "fee": 0,
            }
            if h in deliveries:
                delivery = deliveries[h]
                i = delivery.order.kit
                arrived = i not in diverted
                item = self.ledger[i]
                category = item["category"]
                if item["status"] != "stock" or category not in acceptable or item["through"] < t:
                    raise ArithmeticError("Duplicate, ineligible or expired item")
                item.update(household=h, case=case.id, end=t, status="received" if arrived else "lost")
                row.update(
                    kit=i,
                    category=category,
                    status=delivery.status,
                    delivered=arrived,
                    checked=delivery.sampled,
                    distance_m=delivery.order.distance_m,
                    fee=plan.contract.fee if delivery.payable else 0,
                )
                if arrived:
                    self.received += 1
                    critical_received += int(q.critical)
                    e.received.append({"day": t, "kit": i, "category": category})
                    if len(e.received) == len(case.items):
                        e.closed = t
                        finished.append(case.id)
                        del self.pending[case.id]
                        self.completed += 1
                else:
                    lost += 1
                    for source in ("outreach", "review"):
                        reviews.append(
                            DeliveryReview(period=t, kit=i, household=h, source=source, delivered=False)
                        )
            applicants.append(row)

        remaining = _categories(i for e in self.pending.values() for i in e.remaining)
        quotes = {}
        for category in CATEGORIES:
            offers = [k for k in day.offers if k.category == category]
            quotes[category] = {
                "quantity": len(offers),
                "price": offers[0].purchase_price if offers else None,
            }
        entry = state.history[-1]
        row = {
            "day": t,
            "notice": day.notice,
            "version": entry["version"],
            "phase": council.phase,
            "new_cases": [c.id for c in day.cases],
            "new_units": sum(len(c.items) for c in day.cases),
            "active": len(heads),
            "held": len(plan.held),
            "eligible": len(plan.queue),
            "completed": finished,
            "pending": len(self.pending),
            "remaining": remaining,
            "max_age": max((t - e.case.day + 1 for e in self.pending.values()), default=0),
            "donations": list(day.donations),
            "cash": day.cash,
            "opening_cash": before.available,
            "closing_cash": after.available,
            "fees": result.fee_paid,
            "audit_spend": result.audit_spend,
            "purchase_cost": plan.procurement,
            "reserve": plan.contract.reserve if plan.contract else 0,
            "released": result.released,
            "goods": len(day.goods),
            "purchases": list(purchases),
            "prices": quotes,
            "opening_stock": len(before.stock),
            "stock": _categories(k.category for k in after.stock),
            "expired": list(result.expired),
            "issued": len(plan.orders),
            "received": len(plan.orders) - lost,
            "lost": lost,
            "credited": entry["credited"],
            "audits": plan.contract.audits if plan.contract else 0,
            "critical": entry["critical"],
            "critical_received": critical_received,
            "review": entry["review"],
            "max_with_market": choice.max_with_market,
            "extra_for_next": choice.extra_for_next,
            "reason": plan.reason,
            "contract": entry["contract"],
            "households": applicants,
            "draw": lottery,
        }
        if decision:
            row["allocation"] = decision
        if not (
            row["opening_cash"] + row["cash"]
            == row["purchase_cost"] + row["fees"] + row["audit_spend"] + after.available
            and row["opening_stock"] + row["goods"] + len(purchases)
            == len(after.stock) + row["issued"] + len(result.expired)
            and self.requested == self.received + sum(remaining.values())
            and len(self.cases) == len(self.pending) + self.completed
            and row["issued"] == len({d["household"] for d in applicants if d["kit"]})
            and sum(r["fee"] for r in applicants) == row["fees"]
            and {k.id for k in after.stock} == {i for i, k in self.ledger.items() if k["status"] == "stock"}
        ):
            raise ArithmeticError(f"Daily reconciliation failed on day {t}")
        self.state = state
        self.reviews = tuple(reviews)
        self.rows.append(row)
        return row

    def report(self) -> dict:
        def total(key):
            return sum(row[key] for row in self.rows)

        b = self.state.balance
        c = self.state.council
        summary = {
            "days": b.period,
            "cases": len(self.cases),
            "families": len({e.case.family.id for e in self.cases.values()}),
            "families_served": len({e.case.family.id for e in self.cases.values() if e.received}),
            "completed": self.completed,
            "pending": len(self.pending),
            "requested": self.requested,
            "unmet": self.requested - self.received,
            "received": self.received,
            "issued": b.issued,
            "lost": b.issued - self.received,
            "credited": b.credited,
            "reversed": b.overturned,
            "audits": total("audits"),
            "critical": total("critical"),
            "critical_received": total("critical_received"),
            "donation_count": sum(len(d["donations"]) for d in self.rows),
            "cash": b.funding,
            "goods": total("goods"),
            "bought": sum(len(d["purchases"]) for d in self.rows),
            "purchase_cost": b.purchases,
            "fees": b.fees,
            "audit_spend": b.checks,
            "balance": b.available,
            "stock": len(b.stock),
            "expired": b.expired,
            "cash_constrained_days": sum(d["extra_for_next"] is not None for d in self.rows),
            "max_age": max((d["max_age"] for d in self.rows), default=0),
        }
        report = {
            "model": "dike-continuous-1",
            "config": self.config.model_dump(),
            "title": SCENARIOS[self.config.scenario][0],
            "description": SCENARIOS[self.config.scenario][1],
            "summary": summary,
            "days": self.rows,
            "cases": {key: e.public() for key, e in self.cases.items()},
            "kits": self.ledger,
            "versions": [v.model_dump() for v in c.versions],
            "events": [e.model_dump() for e in c.events if e.outcome != "no_proposal"],
        }
        if self.planner is not None:
            decisions = [day["allocation"] for day in self.rows]
            report["llm"] = {
                "max_score_gap": self.max_score_gap,
                "calls": self.planner.calls,
                "accepted": sum(d["source"] == "llm" for d in decisions),
                "changed": sum(bool(d.get("changed")) for d in decisions),
                "replaced": sum(d.get("replaced", 0) for d in decisions),
                "days_by_reason": dict(Counter(d["reason"] for d in decisions)),
            }
        return report


def run_series(cfg: RunConfig, *, planner: Planner | None = None, max_score_gap: int = 0) -> dict:
    process = Process(cfg, planner=planner, max_score_gap=max_score_gap)
    for day in calendar(cfg):
        process.step(day)
    return process.report()


def quoted_gifts(report: dict) -> tuple[ExtraGift, ExtraGift]:
    """Value ten items at the day-eight quote while keeping market limits in place."""
    price = report["days"][7]["prices"]["Food"]["price"]
    return ExtraGift(day=8, category="Food", amount=10), ExtraGift(day=8, category="Cash", amount=10 * price)


def compare_series(cfg: RunConfig, baseline: dict | None = None) -> list[dict]:
    """Change one condition at a time under the same external events."""
    if baseline is None:
        baseline = run_series(cfg)
    options = [
        ("Baseline", {}),
        ("Flexible order" if not cfg.flexible else "List order", {"flexible": not cfg.flexible}),
        ("No purchases" if cfg.allow_buy else "Allow purchases", {"allow_buy": not cfg.allow_buy}),
    ]
    for field_name, name in (("cash_pct", "Cash"), ("goods_pct", "Goods")):
        original = getattr(cfg, field_name)
        adjusted = original + 25 if original <= 175 else original - 25
        options.append((f"{name} at {adjusted}%", {field_name: adjusted}))
    if cfg.extras:
        options.append(("Remove manual donations", {"extras": []}))
    elif cfg.days >= 8:
        food, equivalent = quoted_gifts(baseline)
        options.extend(
            [
                ("Day 8 · 500 extra credits", {"extras": [{"day": 8, "category": "Cash", "amount": 500}]}),
                ("Day 8 · 10 extra food units", {"extras": [food.model_dump()]}),
                (
                    f"Day 8 · {equivalent.amount} credits at food prices",
                    {"extras": [equivalent.model_dump()]},
                ),
            ]
        )
    if cfg.policy is None:
        options.append(("Lottery throughout", {"policy": Rulebook().model_dump()}))
    else:
        options.append(("Replay two votes", {"policy": None}))
    rows = []
    for label, delta in options:
        setting = RunConfig.model_validate({**cfg.model_dump(), **delta})
        report = baseline if not delta else run_series(setting)
        rows.append({"label": label, "changes": delta, "summary": report["summary"]})
    return rows
