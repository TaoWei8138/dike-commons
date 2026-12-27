"""Allocate standard items to verified households. Requests cannot set priority."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Annotated, Literal, Mapping, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.optimize import linear_sum_assignment

from .policy import Priorities

Key = Annotated[str, Field(strict=True, pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Category = Literal["Food", "Water", "Medicine", "Clothing"]
Source = Literal["registry", "outreach", "review"]
MAX_BATCH = 100


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Point(Record):
    lat: float = Field(ge=-90, le=90, strict=True)
    lng: float = Field(ge=-180, le=180, strict=True)


class Need(Record):
    category: Category
    alternatives: tuple[Category, ...] = Field(default=(), max_length=3)
    critical: bool = Field(strict=True)
    poverty_score: float = Field(ge=0, le=1, strict=True)  # 与 Beneficiary 一致，0 最困难
    site: Point  # 约定领取点，非家庭住址

    @property
    def acceptable(self) -> tuple[Category, ...]:
        return (self.category, *self.alternatives)

    @model_validator(mode="after")
    def distinct(self):
        if len(self.acceptable) != len(set(self.acceptable)):
            raise ValueError("Eligible item categories must be unique")
        return self


class Finding(Record):
    """A snapshot from one verification channel. Identity is an input assumption."""

    source: Source
    household: Key
    need: Need | None  # None 表示该渠道不确认资格


class DeliveryReview(Record):
    """Independent review of a delivery from the previous round."""

    period: int = Field(ge=1, strict=True)
    household: Key
    kit: Key
    source: Source
    delivered: bool = Field(strict=True)


class Kit(Record):
    """A standardized unit with a unique intake ID and a last usable day."""

    id: Key
    category: Category
    site: Point
    purchase_price: int = Field(0, ge=0, le=1_000_000, strict=True)  # 赠品为 0，仅入库时计支
    through: int = Field(ge=1, le=1_000_000, strict=True)  # 最晚可发轮次（含）


class Intake(Record):
    period: int = Field(ge=1, le=1_000_000, strict=True)
    requests: tuple[Key, ...] = Field(default=(), max_length=4 * MAX_BATCH)
    findings: tuple[Finding, ...] = Field(default=(), max_length=4 * MAX_BATCH)
    reviews: tuple[DeliveryReview, ...] = Field(default=(), max_length=4 * MAX_BATCH)
    arrivals: tuple[Kit, ...] = Field(default=(), max_length=MAX_BATCH)
    grant: int = Field(default=0, ge=0, le=10_000_000, strict=True)

    @model_validator(mode="after")
    def check_size(self) -> "Intake":
        if len(set(self.requests)) > MAX_BATCH:
            raise ValueError("too many distinct households")
        if len({k.id for k in self.arrivals}) != len(self.arrivals):
            raise ValueError("duplicate kit in intake")
        return self


def verify(batch: Intake) -> tuple[dict[str, Need], dict[str, str]]:
    """Discard inconsistent sources and require two independent matching findings."""
    evidence = defaultdict(lambda: defaultdict(set))
    for f in batch.findings:
        evidence[f.household][f.source].add(f.need)
    eligible, decisions = {}, {}
    for household in sorted(set(batch.requests)):
        sources = evidence[household]
        votes = Counter(next(iter(s)) for s in sources.values() if len(s) == 1)
        consensus = [need for need, n in votes.items() if n >= 2]
        if not consensus:
            decisions[household] = "needs_evidence"
        elif consensus[0] is None:
            decisions[household] = "ineligible"
        else:
            eligible[household] = consensus[0]
            decisions[household] = "verified"
    return eligible, decisions


class Assignment(Record):
    household: Key
    kit: Key
    distance_m: int = Field(ge=0)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers."""
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(min(1.0, a)))


def distance(a: Point, b: Point) -> int:
    return round(_haversine_km(a.lat, a.lng, b.lat, b.lng) * 1000)


def priority_order(
    needs: dict[str, Need],
    waiting: dict[str, int],
    lottery: list[str],
    priorities: Priorities,
) -> list[str]:
    """Use the active weights and break ties with the same daily lottery."""
    if len(lottery) != len(needs) or set(lottery) != set(needs):
        raise ValueError("lottery must be a permutation of verified households")
    scores = {
        h: priorities.score(needs[h].critical, needs[h].poverty_score, waiting.get(h, 0), rank, len(lottery))
        for rank, h in enumerate(lottery)
    }
    return sorted(lottery, key=scores.get, reverse=True)


class Destination(Protocol):
    """Routing only needs the delivery point and accepted categories."""

    @property
    def site(self) -> Point: ...

    @property
    def acceptable(self) -> tuple[Category, ...]: ...


def feasible_edges(
    needs: Mapping[str, Destination], stock: dict[str, Kit], limit_m: int
) -> dict[str, dict[str, int]]:
    return {
        h: {
            i: d
            for i, k in sorted(stock.items())
            if k.category in need.acceptable and (d := distance(need.site, k.site)) <= limit_m
        }
        for h, need in needs.items()
    }


def winners(order: list[str], edges: dict[str, dict[str, int]]) -> list[str]:
    """Find augmenting paths in priority order while retaining earlier winners."""
    owner: dict[str, str] = {}
    chosen = []

    def augment(h: str, visited: set[str]) -> bool:
        for i in edges[h]:
            if i in visited:
                continue
            visited.add(i)
            if i not in owner or augment(owner[i], visited):
                owner[i] = h
                return True
        return False

    for h in order:
        if augment(h, set()):
            chosen.append(h)
    return chosen


def route(chosen: list[str], stock: dict[str, Kit], edges: dict[str, dict[str, int]]) -> list[Assignment]:
    """For a fixed set of households minimize expiry dates, then total distance."""
    if not chosen:
        return []
    kits = sorted(stock)
    scale = 1 + sum(max(edges[h].values(), default=0) for h in chosen)
    costs = [
        [stock[i].through * scale + edges[h][i] if i in edges[h] else float("inf") for i in kits]
        for h in chosen
    ]
    rows, cols = linear_sum_assignment(costs)
    if len(rows) != len(chosen):
        raise ValueError("infeasible winner set")
    return [
        Assignment(household=chosen[r], kit=kits[c], distance_m=edges[chosen[r]][kits[c]])
        for r, c in zip(rows, cols)
    ]
