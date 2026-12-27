"""Persisted state of one local, fictional organization. Identities live outside this state."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr

from ..policy import Rulebook
from ..renewal import Resolution

ROLES = {
    "applicant": ("申请人", "Applicant"),
    "helper": ("代办人", "Helper"),
    "donor": ("捐赠人", "Donor"),
    "witness": ("社区见证人", "Witness"),
}
ITEMS = {
    "food": ("食品包", "Food parcel"),
    "care": ("日用品包", "Essentials"),
    "warm": ("保暖包", "Warm clothing"),
    "cash": ("模拟资金", "Simulated funds"),
}
STATES = {
    "consent": ("等待本人确认", "Awaiting consent"),
    "queued": ("等待模型评审", "Awaiting review"),
    "reviewing": ("模型评审中", "Under review"),
    "blocked": ("评审暂未完成", "Review on hold"),
    "check": ("请补充说明", "More information needed"),
    "approved": ("已核准", "Approved"),
    "paused": ("已暂停", "Paused"),
    "withdrawn": ("已撤回", "Withdrawn"),
    "ended": ("本期已结束", "Term ended"),
}
STATUS = {
    **STATES,
    "waiting": ("等待物资", "Awaiting supplies"),
    "pickup": ("待签收", "Ready to receive"),
    "received": ("本期已签收", "Received this period"),
    "part": ("已收到部分", "Partly received"),
}


def token(prefix: str) -> str:
    return prefix + secrets.token_hex(5).upper()


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def period_now() -> int:
    now = datetime.now()
    return now.year * 12 + now.month - 1


def period_name(value: int) -> str:
    return f"{value//12}-{value%12+1:02d}"


class Problem(Exception):
    def __init__(self, zh: str, en: str, status: int = 400):
        self.text = (zh, en)
        self.status = status
        super().__init__(en)


def require(
    condition,
    zh="此操作不可用，请刷新后重试。",
    en="Unavailable. Refresh the page and try again.",
    status=400,
):
    if not condition:
        raise Problem(zh, en, status)


def allowed(condition):
    require(condition, "没有这条记录的访问权限。", "This record is unavailable to your account.", 403)


class Note(BaseModel):
    at: str = Field(default_factory=stamp)
    text: tuple[str, str]
    case_id: str = ""
    seen: bool = False


class Request(BaseModel):
    id: str = Field(default_factory=lambda: token("A"))
    owner: str = ""
    helper: str = ""
    witness: str = ""
    thanked: bool = False
    # Only a digest of the one-use handover code is retained.
    handover: str = ""
    item: str
    statement: str
    evidence: str = ""
    urgent: bool
    units: int
    months: int
    listed: bool = False
    state: Literal[
        "consent", "queued", "reviewing", "blocked", "check", "approved", "paused", "withdrawn", "ended"
    ]
    created: str = Field(default_factory=stamp)
    start: int
    until: int = 0
    version: int = 1
    previous: int = 0
    result: Resolution | None = None
    reviewer: str = ""
    external_review: bool = False
    events: list[Note] = []
    reasons: list[str] = []
    job: str = ""
    job_time: float = 0

    def update(self, zh, en):
        self.events.append(Note(text=(zh, en)))


class Gift(BaseModel):
    id: str = Field(default_factory=lambda: token("G"))
    member: str
    item: str
    units: int
    target: str = ""
    start: int
    until: int
    running: bool = True
    last: int = -1


class Deposit(BaseModel):
    id: str = Field(default_factory=lambda: token("D"))
    gift: str
    period: int
    amount: int
    left: int
    unrestricted: bool = False


class Delivery(BaseModel):
    id: str = Field(default_factory=lambda: token("P"))
    case: str
    deposit: str
    period: int
    amount: int
    status: Literal["reserved", "ready", "received", "released"]
    when: str = Field(default_factory=stamp)
    received_at: str = ""


class Proposal(BaseModel):
    id: str = Field(default_factory=lambda: token("V"))
    author: str
    title: str
    reason: str
    field: str
    value: int
    original: int
    opened: int
    version: int
    phase: str = "open"
    eligible: dict[str, str] = {}
    votes: dict[str, bool] = {}
    confirmed: dict[str, bool] = {}
    comments: list[tuple[str, str]] = []
    trial: list[dict] = []


class Entry(BaseModel):
    """Recorded in the same transaction as the application or stock change."""

    seq: int
    period: int
    version: int
    step: int = 0
    at: str = Field(default_factory=stamp)
    kind: str
    case: str = ""
    gift: str = ""
    deposit: str = ""
    delivery: str = ""
    data: dict = {}


class Run(BaseModel):
    running: bool = False
    interval: int = 6
    next_tick: float = 0
    cycles: int = 0
    arrivals: int = 0
    gifts: bool = True
    households: bool = True
    en: bool = False
    # Only synthetic applicants appear here. Their accounts cannot be
    # selected by participants or counted toward the electorate.
    actors: dict[str, str] = {}
    outstanding: dict[str, str] = {}
    accelerated_until: int = 96


class Space(BaseModel):
    live: Run | None = None
    demo: bool = False
    period: int = Field(default_factory=period_now)
    lottery: int = Field(default_factory=lambda: secrets.randbits(31))
    members: dict[str, str] = {}
    requests: dict[str, Request] = {}
    gifts: dict[str, Gift] = {}
    deposits: dict[str, Deposit] = {}
    deliveries: dict[str, Delivery] = {}
    inbox: dict[str, list[Note]] = {}
    policy: Rulebook = Rulebook()
    version: int = 1
    proposals: dict[str, Proposal] = {}
    journal: list[Entry] = []
    _fictional_ids: bool = PrivateAttr(default=False)
    _step: int = PrivateAttr(default=0)

    def identifier(self, prefix):
        if self._fictional_ids:
            collection = {"G": self.gifts, "D": self.deposits, "P": self.deliveries}[prefix]
            return f"{prefix}{len(collection)+1:03d}"
        return token(prefix)

    def log(self, event_type, *, case="", gift="", deposit="", delivery="", **data):
        if delivery:
            x = self.deliveries[delivery]
            case, deposit = x.case, x.deposit
            data.update(units=x.amount, due=x.period)
        if deposit:
            d = self.deposits[deposit]
            gift = d.gift
            data.update(left=d.left)
        if gift:
            data.update(item=self.gifts[gift].item)
        seq = len(self.journal) + 1
        self.journal.append(
            Entry(
                seq=seq,
                kind=event_type,
                step=self._step,
                period=self.period,
                version=self.version,
                case=case,
                gift=gift,
                deposit=deposit,
                delivery=delivery,
                data=data,
            )
        )
        return seq

    def notify(self, member, zh, en, case_id=""):
        if member:
            self.inbox.setdefault(member, []).append(Note(text=(zh, en), case_id=case_id))

    def event(self, request, zh, en):
        request.update(zh, en)
        for who in (request.owner, request.helper):
            self.notify(who, zh, en, request.id)

    def own(self, who, key) -> Request:
        r = self.requests.get(key)
        allowed(r and who and who == r.owner)
        return r

    def related(self, who, key) -> Request:
        r = self.requests.get(key)
        allowed(r and who and who in (r.owner, r.helper))
        return r

    def deliveries_for(self, r):
        return [x for x in self.deliveries.values() if x.case == r.id and x.status != "released"]

    def quantity(self, r, month=None):
        month = self.period if month is None else month
        return sum(x.amount for x in self.deliveries_for(r) if x.period == month)

    def pending(self, r):
        return [x for x in self.deliveries_for(r) if x.status == "ready"]

    def direct_paid(self, r):
        return any(
            x.period == self.period
            and self.gifts[self.deposits[x.deposit].gift].target
            and not self.deposits[x.deposit].unrestricted
            for x in self.deliveries_for(r)
        )

    def status(self, r):
        if self.pending(r):
            return "pickup"
        if r.state != "approved":
            return r.state
        got = self.quantity(r)
        return "waiting" if not got else "part" if got < r.result.units else "received"

    def shortages(self):
        counts = dict.fromkeys(list(ITEMS)[:-1], 0)
        for r in self.requests.values():
            if r.state == "approved":
                counts[r.item] += max(0, r.result.units - self.quantity(r))
        return counts
