"""Run the same supply stream under different award decisions, then unblind outcomes."""

from __future__ import annotations

import csv
import json
import re
from importlib.resources import files
from collections import Counter
from dataclasses import dataclass
from random import Random
from statistics import mean
from typing import TYPE_CHECKING

from .allocation import Category, Point, feasible_edges, route
from .claims import Dossier
from .incentives import Rules
from .market import select
from .scenarios import SITES, Day, RunConfig, supply_day

if TYPE_CHECKING:
    from .review import Decision, Experiment

DAYS = {"today": 0, "next": 1, "later": 3, "hold": None}
POLICIES = {
    "claimed": "照单批准",
    "visit": "按当天走访扣减",
    "records": "走访＋同批复核扣减",
    "initial": "模型初审",
    "review": "模型初审＋次日复核",
    "paid": "复核每案另扣 5 点",
    "urgent": "复核＋紧急首份优先",
    "records_urgent": "同批记录扣减＋紧急首份优先",
}


@dataclass(frozen=True)
class Request:
    """Operational inputs only. Neither true quantity nor true deadline is available."""

    id: str
    day: int
    site: Point
    acceptable: tuple[Category, ...]
    ready: int | None = None

    @property
    def available(self) -> int:
        return max(self.day, self.ready or self.day)


@dataclass(frozen=True)
class Award:
    units: int
    due: int | None

    @classmethod
    def from_decision(cls, day: int, decision: Decision) -> Award:
        offset = DAYS[decision.priority]
        return cls(decision.units, None if offset is None else day + offset)


def policies(cases: list[Dossier], first: dict[str, Decision], followup: dict[str, Decision]):
    claims, visits, awards, revised, records = {}, {}, {}, {}, {}
    for c in cases:
        due = c.day + (0, 1, 3)[c.claimed_time]
        claims[c.id] = Award(c.requested, due)
        visit = re.match(r"今天走访：见到可供(\d+)人", c.visit)
        units = min(c.requested, c.people - int(visit[1])) if visit else c.requested
        visits[c.id] = Award(units, due if units else None)
        awards[c.id] = Award.from_decision(c.day, first[c.id])
        if c.id in followup:
            revised[c.id] = Award.from_decision(c.day, followup[c.id])
            receipt = re.search(r"申请当天有(\d+)人", c.followup)
            if receipt:
                units = min(c.requested, c.people - int(receipt[1]))
            records[c.id] = Award(units, due if units else None)
    return {
        "claimed": (claims, {}, 0),
        "visit": (visits, {}, 0),
        "initial": (awards, {}, 0),
        "records": (visits, records, 0),
        "review": (awards, revised, 0),
        "paid": (awards, revised, 5),
        "urgent": (awards, revised, 0, True),
        "records_urgent": (visits, records, 0, True),
    }


def dispatch(
    requests: list[Request],
    supplies: list[Day],
    draws: dict,
    first: dict[str, Award],
    revisions: dict[str, Award],
    review_cost: int,
    protect_urgent: bool = False,
) -> dict:
    """Model decisions set quantities and deadlines. Matching handles physical constraints."""
    cash = 0
    rules = Rules()
    stock = {}
    days = []
    active = first.copy()
    activated = {}
    received = {r.id: [] for r in requests}
    for day in supplies:
        t = day.number
        opening = cash
        cash += day.cash
        before = len(stock)
        expired = [i for i, k in stock.items() if k.through < t]
        for i in expired:
            del stock[i]
        stock.update({k.id: k for k in day.goods})
        checks = []
        for r in requests:
            if r.available < t and r.id in revisions and r.id not in activated and cash >= review_cost:
                active[r.id] = revisions[r.id]
                activated[r.id] = t
                checks.append(r.id)
                cash -= review_cost

        pending = {r.id: r for r in requests if r.available <= t and len(received[r.id]) < active[r.id].units}
        order = sorted(pending, key=lambda h: (active[h].due, len(received[h]), pending[h].day, draws[t][h]))
        market = {k.id: k for k in day.offers}
        edges = feasible_edges(pending, stock | market, rules.max_distance_m)
        prices = {
            h: {i: market[i].purchase_price if i in market else 0 for i in choices}
            for h, choices in edges.items()
        }
        protected = ()
        if protect_urgent:
            same_day = [h for h in order if pending[h].available == t and active[h].due <= t]
            if same_day:
                protected = select(same_day, prices, rules, 0, cash).households
                order = [*protected, *(h for h in order if h not in protected)]
        plan = select(order, prices, rules, 0, cash, protected=len(protected))
        stock.update({i: market[i] for i in plan.buy})
        purchases = sum(market[i].purchase_price for i in plan.buy)
        orders = route(list(plan.households), stock, edges)
        if not set(plan.buy) <= {a.kit for a in orders}:
            raise ArithmeticError("Unassigned market purchase")
        # Perfect arrivals isolate assessment errors from field losses. Charge all contracted fees.
        fees = plan.terms.fee * len(orders) if plan.terms else 0
        audits = plan.terms.audits * rules.audit_cost if plan.terms else 0
        cash -= purchases + fees + audits
        shipments = []
        for a in orders:
            kit = stock.pop(a.kit)
            received[a.household].append(t)
            shipments.append(
                {
                    "id": a.household,
                    "kit": a.kit,
                    "item": kit.category,
                    "price": kit.purchase_price,
                    "distance_m": a.distance_m,
                }
            )
        if (
            cash < 0
            or before + len(day.goods) + len(plan.buy) != len(stock) + len(orders) + len(expired)
            or len(orders) != len({a.household for a in orders})
        ):
            raise ArithmeticError("Review trial ledger failed")
        days.append(
            dict(
                day=t,
                opening=opening,
                cash=day.cash,
                goods=len(day.goods),
                purchases=purchases,
                bought=len(plan.buy),
                fees=fees,
                audits=audits,
                checked=checks,
                check_spend=len(checks) * review_cost,
                protected=list(protected),
                closing=cash,
                expired=len(expired),
                stock=len(stock),
                shipments=shipments,
            )
        )
    return {"days": days, "received": received, "activated": activated}


def score_dispatch(cases: list[Dossier], path: dict) -> dict:
    """Reconstruct the first useful units per case only after the dispatch path closes."""
    days = path["days"]
    arrived = path["received"]
    useful = {c.id: min(c.need, len(arrived[c.id])) for c in cases}
    urgent = [c for c in cases if c.need and c.deadline == 0]
    delivered = sum(map(len, arrived.values()))
    totals = {
        key: sum(day[key] for day in days)
        for key in ("cash", "goods", "bought", "purchases", "fees", "audits", "check_spend", "expired")
    }
    return dict(
        **totals,
        balance=days[-1]["closing"],
        stock=days[-1]["stock"],
        reached=sum(q > 0 for q in useful.values()),
        completed=sum(c.need > 0 and useful[c.id] == c.need for c in cases),
        urgent_on_time=sum(c.day in arrived[c.id] for c in urgent),
        delivered=delivered,
        useful=sum(useful.values()),
        excess=delivered - sum(useful.values()),
        unnecessary=sum(len(arrived[c.id]) for c in cases if c.need == 0),
        unmet=sum(c.need for c in cases) - sum(useful.values()),
        checks=len(path["activated"]),
    )


def score_reviews(cases, decisions):
    counts = Counter(d.decision for d in decisions.values())
    return dict(
        counts=dict(counts),
        resolved_correct=sum(
            decisions[c.id].decision != "check" and decisions[c.id].units == c.need for c in cases
        ),
        honest_full=sum(c.kind == "honest" and decisions[c.id].decision == "full" for c in cases),
        honest_held=sum(c.kind == "honest" and decisions[c.id].decision == "check" for c in cases),
        genuine_denied=sum(c.need > 0 and decisions[c.id].decision == "decline" for c in cases),
        inflated_exact=sum(c.kind == "inflated" and decisions[c.id].units == c.need for c in cases),
        zero_approved=sum(not c.need and decisions[c.id].units > 0 for c in cases),
        over_units=sum(max(decisions[c.id].units - c.need, 0) for c in cases),
        missing_units=sum(max(c.need - decisions[c.id].units, 0) for c in cases),
        approved=sum(d.units for d in decisions.values()),
        timing_correct=sum(
            c.need > 0 and DAYS[decisions[c.id].priority] == (0, 1, 3)[c.deadline] for c in cases
        ),
    )


def queue_draws(exp: Experiment, requests: list[Request]) -> dict:
    """Freeze tie breaks across paired runs, even for temporarily unreachable households."""
    return {
        t: {r.id: i for i, r in enumerate(Random(f"queue/{exp.seed}/{t}").sample(requests, len(requests)))}
        for t in range(1, exp.config["days"] + 1)
    }


def supply_stream(exp: Experiment, index: int) -> tuple[int, list[Day]]:
    cfg = RunConfig(
        seed=(exp.seed + index) % (2**31), scenario=exp.config["scenario"], days=exp.config["days"]
    )
    return cfg.seed, [supply_day(cfg, t) for t in range(1, cfg.days + 1)]


def assess(exp: Experiment, trials: int):
    if exp.pending()[0] != "complete":
        raise ValueError("Finish all blind reviews before scoring")
    if not 1 <= trials <= 500:
        raise ValueError("Choose 1–500 supply trials")
    first = exp.locked["initial"]
    revised = exp.locked.get("followup", {})
    final = first | revised
    cases = exp.cases
    requests = [Request(c.id, c.day, SITES[c.site], (c.item,)) for c in cases]
    plans = policies(cases, first, revised)
    draws = queue_draws(exp, requests)
    rows = []
    paths = {}
    for index in range(trials):
        seed, supplies = supply_stream(exp, index)
        for label, args in plans.items():
            path = dispatch(requests, supplies, draws, *args)
            result = score_dispatch(cases, path)
            rows.append({"seed": seed, "policy": label, **result})
            if index == 0:
                paths[label] = dict(**path, summary=result)
    means = {}
    for label in plans:
        group = [r for r in rows if r["policy"] == label]
        means[label] = {k: round(mean(r[k] for r in group), 2) for k in paths[label]["summary"]}
    compared = {}
    for label in plans:
        if label == "review":
            continue
        a = [r for r in rows if r["policy"] == label]
        b = [r for r in rows if r["policy"] == "review"]
        compared[label] = {}
        for key in ("useful", "excess", "completed", "urgent_on_time"):
            diff = [y[key] - x[key] for x, y in zip(a, b, strict=True)]
            compared[label][key] = {
                "higher": sum(d > 0 for d in diff),
                "equal": diff.count(0),
                "lower": sum(d < 0 for d in diff),
                "mean_delta": round(mean(diff), 2),
            }

    details = []
    for c in cases:
        details.append(
            {
                **c.public(followup=c.id in revised),
                "day": c.day,
                "site": c.site,
                "kind": c.kind,
                "need": c.need,
                "deadline": (0, 1, 3)[c.deadline] if c.need else None,
                "style": c.style,
                "first": first[c.id].model_dump(mode="json"),
                "final": final[c.id].model_dump(mode="json"),
                "rechecked": c.id in revised,
                "delivered": paths["review"]["received"][c.id],
            }
        )
    pairs = []
    alternatives = {f["id"]: f["statement"] for f in exp.reworded()}
    for alias, original in exp.pairs.items():
        a, b = first[original], exp.locked["style"][alias]
        pairs.append(
            dict(
                id=original,
                alias=alias,
                statement=alternatives[alias],
                alternative=b.model_dump(mode="json"),
                changed=(a.decision, a.units, a.priority) != (b.decision, b.units, b.priority),
            )
        )
    return dict(
        config=exp.config,
        commitment=exp.state["commitment"],
        source=sorted({b["source"] for b in exp.state["batches"]}),
        cases=details,
        types=dict(Counter(c.kind for c in cases)),
        requested=sum(c.requested for c in cases),
        needed=sum(c.need for c in cases),
        urgent=sum(c.need > 0 and c.deadline == 0 for c in cases),
        initial=score_reviews(cases, first),
        final=score_reviews(cases, final),
        pairs=pairs,
        paths=paths,
        means=means,
        trials=trials,
        comparisons=compared,
    ), rows


def report(exp: Experiment, trials: int = 1):
    from .review import save_json

    result, rows = assess(exp, trials)
    result["policies"] = POLICIES
    save_json(exp.path / "report.json", result)
    with (exp.path / "supply_trials.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    template = files("dike").joinpath("review.html").read_text(encoding="utf-8")
    safe = json.dumps(result, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (exp.path / "index.html").write_text(template.replace("@@DATA@@", safe), encoding="utf-8")
