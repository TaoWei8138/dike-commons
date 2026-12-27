"""Generate synthetic households, donation streams and market quotes independently."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random
from typing import Literal

from pydantic import Field, model_validator

from .allocation import Category, Kit, Point, Record
from .policy import Rulebook

Scenario = Literal["community", "flood", "winter", "gap"]
SCENARIOS = {
    "community": (
        "Everyday needs",
        "Households lose income or face higher care costs. Donations of money and supplies vary from day to day.",
    ),
    "flood": (
        "Flood relief",
        "On days 5–9, requests surge in Riverside and water prices rise. A wave of donations follows.",
    ),
    "winter": (
        "Cold snap",
        "On days 4–12, households need warm clothing and care kits. Most gifts are food and water, and suppliers have little clothing to sell.",
    ),
    "gap": (
        "Cash shortfall",
        "Cash donations stop on days 7–14 while supplies keep coming. Cash returns on day 15. Watch the backlog and expired stock.",
    ),
}
CATEGORIES: dict[Category, str] = {
    "Food": "Food",
    "Water": "Water",
    "Medicine": "Care kit",
    "Clothing": "Warm clothing",
}
# 三个假想领取点。两端不能直接互送，中间的集散点可覆盖三个片区。
SITES = {
    "Riverside": Point(lat=30.0, lng=119.86),
    "Central": Point(lat=30.0, lng=120.0),
    "North Ridge": Point(lat=30.0, lng=120.14),
}
CASH_DONORS = (
    "Neighborhood mutual aid group",
    "Anonymous resident",
    "Alumni group",
    "Local shop",
    "Returning volunteer",
    "Local family",
)
GOODS_DONORS = (
    "Local grocery",
    "Riverside shop",
    "Neighborhood center",
    "North Ridge workshop",
    "Community warehouse",
    "Residents’ group",
)
PRICE = {"Food": 35, "Water": 15, "Medicine": 54, "Clothing": 76}
SHELF = {"Food": (0, 2), "Water": (1, 3), "Medicine": (1, 4), "Clothing": (2, 4)}


class ExtraGift(Record):
    day: int = Field(ge=1, le=90, strict=True)
    category: Category | Literal["Cash"]
    amount: int = Field(ge=1, le=100_000, strict=True)


class RunConfig(Record):
    scenario: Scenario = "winter"
    days: int = Field(30, ge=1, le=90, strict=True)
    seed: int = Field(20261226, ge=0, le=2_147_483_647, strict=True)
    cash_pct: int = Field(100, ge=0, le=200, strict=True)
    goods_pct: int = Field(100, ge=0, le=200, strict=True)
    allow_buy: bool = Field(True, strict=True)
    flexible: bool = Field(False, strict=True)
    extras: tuple[ExtraGift, ...] = Field(default=(), max_length=90)
    # 传入一份规则时固定执行，否则在独立沙盘重演两次模拟议事。
    policy: Rulebook | None = None

    @model_validator(mode="after")
    def extra_capacity(self):
        # 五日内常规入库最多 70 份，预留 16 个市场报价名额，余量给手动追加。
        amounts = [0] * (self.days + 1)
        for gift in self.extras:
            if gift.day > self.days:
                raise ValueError("Donation day exceeds the simulation period")
            if gift.category != "Cash":
                amounts[gift.day] += gift.amount
        if any(sum(amounts[max(1, t - 4) : t + 1]) > 14 for t in range(1, self.days + 1)):
            raise ValueError("Add at most 14 units of goods in any five consecutive days")
        return self

    def random(self, day: int, source: str) -> Random:
        # 模型不读未来。不同随机流让增减现金、改变规则都不会重抽家庭或供应商。
        return Random(f"dike-continuous-1/{self.seed}/{self.scenario}/{day}/{source}")


@dataclass(frozen=True)
class Family:
    id: str
    area: str
    poverty: float


@dataclass(frozen=True)
class Case:
    id: str
    family: Family
    day: int
    cause: str
    items: tuple[Category, ...]
    verified_on: int
    urgent_on: int


@dataclass(frozen=True)
class Day:
    number: int
    notice: str
    cases: tuple[Case, ...]
    donations: tuple[dict, ...]
    goods: tuple[Kit, ...]
    offers: tuple[Kit, ...]

    @property
    def cash(self) -> int:
        return sum(gift["cash"] for gift in self.donations)


# 困难、所需标准包的领取顺序、起初紧急概率、持续未解决后升级天数
FORMS = (
    ("Food shortage after a work stoppage", ("Food", "Food", "Food"), 20, 5),
    ("Lost income while caring for family", ("Food", "Medicine"), 30, 4),
    ("Emergency move, missing essentials", ("Clothing", "Food"), 15, 6),
    ("Water supply interruption", ("Water", "Water"), 55, 2),
    ("Missing care supplies during recovery", ("Medicine", "Medicine"), 45, 3),
    ("Flooded home, temporary housing", ("Water", "Food", "Clothing"), 75, 2),
    ("Floodwater contaminated drinking water", ("Water", "Water", "Food"), 80, 1),
    ("No warm clothes for the cold snap", ("Clothing", "Clothing"), 65, 2),
    ("Winter support for someone living alone", ("Clothing", "Medicine", "Food"), 55, 3),
)


def _families(cfg: RunConfig) -> list[Family]:
    rng = cfg.random(0, "residents")
    residents = [Family(f"H{i:03}", rng.choice(tuple(SITES)), rng.randint(2, 95) / 100) for i in range(1, 73)]
    rng.shuffle(residents)
    return residents


def _arrivals(cfg: RunConfig, day: int, residents: list[Family], count: int) -> tuple[Case, ...]:
    rng = cfg.random(day, "cases")
    flood = cfg.scenario == "flood" and 5 <= day <= 9
    winter = cfg.scenario == "winter" and 4 <= day <= 12
    total = rng.randint(8, 11) if day == 1 else rng.randint(1, 3)
    if flood:
        total += rng.randint(3, 5)
    if winter:
        total += rng.randint(1, 3)
    cases = []
    for index in range(total):
        # 每个家庭每次只计一份排队权。相隔一段时间后同一家庭可以再遇到新困难。
        family = residents[(count + index) % len(residents)]
        if flood and rng.random() < 0.85:
            kind = rng.choice((5, 6))
        elif winter and rng.random() < 0.82:
            kind = rng.choice((7, 8))
        else:
            kind = rng.choices(range(5), weights=(32, 21, 15, 17, 15))[0]
        cause, items, risk, delay = FORMS[kind]
        urgent = day if rng.randrange(100) < risk else day + delay
        confirmed = day + (rng.randint(1, 2) if rng.random() < 0.09 else 0)
        cases.append(Case(f"C{count+index+1:03}", family, day, cause, items, confirmed, urgent))
    return tuple(cases)


def _gifts(cfg: RunConfig, day: int) -> tuple[tuple[dict, ...], tuple[Kit, ...]]:
    cash_rng = cfg.random(day, "cash")
    gift_rng = cfg.random(day, "in-kind")
    cash_count = cash_rng.choices(range(5), weights=(8, 23, 37, 24, 8))[0]
    quantity = gift_rng.randint(0, 6)
    weights = (44, 24, 13, 19)
    if cfg.scenario == "flood" and 7 <= day <= 12:
        quantity = gift_rng.randint(5, 7)
        cash_count += 2
        weights = (36, 43, 9, 12)
    if cfg.scenario == "winter" and 4 <= day <= 12:
        weights = (62, 29, 6, 3)
        quantity = gift_rng.randint(4, 7)
    if cfg.scenario == "gap":
        if 7 <= day <= 14:
            quantity = gift_rng.randint(4, 7)
            cash_count = 0
        if day == 15:
            cash_count = 5
    donations = []
    for i in range(cash_count):
        donor = cash_rng.choice(CASH_DONORS)
        amount = (cash_rng.choice((25, 40, 60, 75, 100, 120, 150)) * cfg.cash_pct + 50) // 100
        if amount:
            donations.append(
                {
                    "id": f"D{day:02}M{i+1}",
                    "donor": donor,
                    "cash": amount,
                    "quantity": 0,
                    "category": None,
                    "through": None,
                    "area": None,
                    "kits": [],
                }
            )
    goods = []
    quantity = (quantity * cfg.goods_pct + 50) // 100
    while quantity:
        units = min(quantity, gift_rng.choice((1, 1, 2, 3)))
        category = gift_rng.choices(tuple(CATEGORIES), weights=weights)[0]
        area = gift_rng.choice(tuple(SITES))
        through = day + gift_rng.randint(*SHELF[category])
        ref = f"D{day:02}G{len(goods)+1:02}"
        ids = [f"{ref}-{i+1}" for i in range(units)]
        donations.append(
            {
                "id": ref,
                "donor": gift_rng.choice(GOODS_DONORS),
                "cash": 0,
                "quantity": units,
                "category": category,
                "area": area,
                "through": through,
                "kits": ids,
            }
        )
        goods.extend(Kit(id=i, category=category, site=SITES[area], through=through) for i in ids)
        quantity -= units
    for n, addition in enumerate((e for e in cfg.extras if e.day == day), 1):
        ref = f"EX{day:02}-{n}"
        cash = addition.category == "Cash"
        quantity = 0 if cash else addition.amount
        through = None if cash else day + SHELF[addition.category][1]
        ids = [f"{ref}-{i+1}" for i in range(quantity)]
        donations.append(
            {
                "id": ref,
                "donor": "Manual donation",
                "cash": addition.amount if cash else 0,
                "quantity": quantity,
                "category": None if cash else addition.category,
                "area": None if cash else "Central",
                "through": through,
                "kits": ids,
            }
        )
        if not cash:
            goods.extend(
                Kit(id=i, category=addition.category, site=SITES["Central"], through=through) for i in ids
            )
    return tuple(donations), tuple(goods)


def _quotes(cfg: RunConfig, day: int) -> tuple[Kit, ...]:
    rng = cfg.random(day, "market")
    offers = []
    for category, amount in PRICE.items():
        limit = rng.randint(1, 4)
        if cfg.scenario == "flood" and 5 <= day <= 9 and category == "Water":
            amount *= 2
            limit = rng.randint(1, 2)
        if cfg.scenario == "winter" and 4 <= day <= 12 and category == "Clothing":
            amount = 105
            limit = rng.randint(0, 1)
        price = (amount * rng.randint(90, 110) + 50) // 100
        for i in range(limit):
            offers.append(
                Kit(
                    id=f"P{day:02}{category[0]}{i+1}",
                    category=category,
                    site=SITES["Central"],
                    through=day + 4,
                    purchase_price=price,
                )
            )
    return tuple(offers)


def supply_day(cfg: RunConfig, day: int, notice: str = "", cases: tuple[Case, ...] = ()) -> Day:
    """Draw donations and quotes independently of applicants and review decisions."""
    gifts, goods = _gifts(cfg, day)
    return Day(day, notice, cases, gifts, goods, _quotes(cfg, day))


def calendar(cfg: RunConfig):
    """Generate one day at a time. A shorter run is a prefix of a longer one."""
    residents = _families(cfg)
    if cfg.scenario == "flood":
        # 暴雨阶段将更多受灾家庭放在河湾。其他时候不更改已入册家庭的地点。
        bank = [r for r in residents if r.area == "Riverside"]
        other = [r for r in residents if r.area != "Riverside"]
        residents = other[:18] + bank + other[18:]
    notices = {
        "flood": {
            5: "Flooding begins. Drinking water is scarce.",
            7: "Community donations arrive.",
            10: "Water prices fall.",
            13: "The donation drive ends.",
        },
        "winter": {
            4: "Temperatures drop. Warm clothing is scarce.",
            13: "The cold snap ends and clothing supplies recover.",
        },
        "gap": {7: "Cash donations stop. Supplies keep arriving.", 15: "Cash donations resume."},
        "community": {},
    }
    count = 0
    for day in range(1, cfg.days + 1):
        incoming = _arrivals(cfg, day, residents, count)
        count += len(incoming)
        yield supply_day(cfg, day, notices[cfg.scenario].get(day, ""), incoming)
