"""Fictional, time-ordered renewal files. Only current evidence goes into review packets."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random

from pydantic import Field

from .llm import Planner
from .policy import Article
from .review import digest, save_json

MONTHS = 12
PROMPT = """你负责虚构食品援助的续助评审。只根据本月收到的材料，独立判断各家庭目前的缺口、急迫性和支持时长。
S 是本人确认的需求更新，A 是走访，B 是另一机构的实物覆盖核对，两者均已扣除其他来源；它们描述同一缺口，不能相加。
每月一份对应一个人的基本食品。证据可能错误。不能凭语气、材料缺失、曾经暂停或再次申请推断失信。
units 为建议每月发放份数，上限 requested。months 为覆盖月数（含本月），上限 consent_months。紧急 urgent 表示本期第一份不能等。
kind 为 fund（核准）、bridge（短期补证且限本月一份）、pause（本人撤回或两份实证一致为零）或 check（需补证，暂未核准）。
本人要求暂停则必须暂停。失联时仅在事前同意、有上期有效计划时可发一份过渡。金额、库存、承诺由后续程序处理。
暂停和待核的份数、月数为零且 urgent 为 false。用中文写一句具体依据和不确定性。每条申请只返回一次，不得遗漏。
只返回 JSON 对象，格式 {"reviews":[{"id":"N100","kind":"fund","units":1,"months":2,"urgent":false,"reason":"两条记录支持两个月的缺口。"}]}"""

STORIES = (
    "工地停工，工资延期",
    "照护家人，暂时无法接活",
    "出租屋受灾，临时安置",
    "临时工工时锐减",
    "摊位停业，周转中断",
    "家中主要劳动力在恢复期",
    "季节性停工，等下次开工",
    "原有供餐点关闭，等候转接",
)


@dataclass(frozen=True)
class Notice:
    id: str
    household: str
    month: int
    consent_months: int
    requested: int
    statement: str
    visit: int | None
    other: int | None
    unreachable: bool
    need: int
    urgent: bool

    def public(self, previous: int) -> dict:
        def evidence(units):
            return "本期无法核实" if units is None else f"每月还缺{units}份"

        return dict(
            id=self.id,
            household=self.household,
            requested=self.requested,
            consent_months=self.consent_months,
            previous_units=previous,
            unreachable=self.unreachable,
            S=self.statement,
            A=evidence(self.visit),
            B=evidence(self.other),
        )


def generate(seed: int) -> list[Notice]:
    """Arrival patterns are independent of gifts, review decisions and the policy under test."""
    rng = Random(f"renewal1/{seed}")
    ids = iter(rng.sample(range(100, 1000), 200))
    handles = iter(rng.sample(range(100, 1000), 100))
    result = []
    for i in range(30):
        household = f"H{next(handles)}"
        story = rng.choice(STORIES)
        recurring = i < 12
        start = 1 + i % 4 if recurring else rng.randint(2, MONTHS)
        end = (
            min(MONTHS, start + rng.randint(6, 10) - 1)
            if recurring
            else min(MONTHS, start + rng.choice((0, 0, 1)))
        )
        people = rng.randint(1, 3)
        need = people
        t = start
        step = 0
        prior_request = 0
        while t <= end:
            pause = recurring and step == 1 and i % 4 == 0
            lost = recurring and step == 1 and i % 4 == 1
            if pause:
                need = 0
            elif not need:
                need = rng.randint(1, people)
            elif step and not lost:
                need = max(1, need - rng.choice((0, 0, 1)))
            months = 1 if pause or lost else min(end - t + 1, rng.choice((2, 3)))
            # One previously confirmed situation can change before its review date.
            early = step == 0 and i in (0, 4, 8) and months > 1
            exaggerated = not pause and not lost and rng.random() < 0.19
            if exaggerated:
                need = max(0, need - 1)
            age = rng.random() < 0.43
            urgent = need > 0 and age
            reported = age or (exaggerated and rng.random() < 0.65)
            request = prior_request if lost else min(people, need + int(exaggerated))
            if pause:
                text = "本人确认这个月已有供餐，主动暂停。以后是否仍需帮助，另行申请。"
            elif lost:
                text = "本月线下回访没有联系上。上次申请已明示同意在联系中断时仅延续一份一个月。"
            else:
                change = "首次申请" if not step else "情况更新"
                when = "本期第一份急需，家中已断粮" if reported else "本期尚有少量储粮，可短暂等候"
                text = f"{change}。{story}。家中{people}人，申请每月{request}份，持续{months}个月。{when}。"

            def reading():
                x = rng.random()
                if x < 0.13:
                    return None
                if x < 0.25:
                    return rng.choice([j for j in range(people + 1) if j != need])
                return need

            a, b = (None, None) if lost or pause else (reading(), reading())
            result.append(
                Notice(f"N{next(ids)}", household, t, months, request, text, a, b, lost, need, urgent)
            )
            t += months - int(early)
            step += 1
            prior_request = request
    return sorted(result, key=lambda e: (e.month, e.id))


class Resolution(Article):
    id: str = Field(pattern=r"^N[0-9]{3}$")
    kind: str = Field(pattern=r"^(fund|bridge|pause|check)$")
    units: int = Field(ge=0, le=3)
    months: int = Field(ge=0, le=3)
    urgent: bool
    reason: str = Field(min_length=4, max_length=240)

    def validate_for(self, form: dict):
        positive = self.kind in ("fund", "bridge")
        if len(self.reason.strip()) < 4:
            raise ValueError("Give an explicit reason for each review")
        if self.id != form["id"] or self.units > form["requested"] or self.months > form["consent_months"]:
            raise ValueError("Review exceeds the consented quantity or period")
        if (self.units > 0) != positive or (self.months > 0) != positive or (not positive and self.urgent):
            raise ValueError("Inconsistent term or quantity")
        if self.kind == "bridge" and (self.units, self.months) != (1, 1):
            raise ValueError("Only one unit this month can be bridged")
        if form["requested"] == 0 and self.kind != "pause":
            raise ValueError("Honor the beneficiary's withdrawal")
        if self.kind == "pause" and form["requested"] and not form["A"] == form["B"] == "每月还缺0份":
            raise ValueError("No authorization for a denial")
        if form["unreachable"] and positive and (self.kind != "bridge" or not form["previous_units"]):
            raise ValueError("No valid pre-authorized bridge")


class Decisions(Article):
    reviews: tuple[Resolution, ...] = Field(min_length=1, max_length=30)

    def validate_for(self, forms):
        keys = {f["id"]: f for f in forms}
        if len(forms) != len(self.reviews) or {r.id for r in self.reviews} != keys.keys():
            raise ValueError("Return exactly one decision for each current file")
        for r in self.reviews:
            r.validate_for(keys[r.id])


class RenewalBook:
    """One month per decision batch. Each later packet is derived from locked earlier decisions."""

    def __init__(self, path: Path):
        self.path = path
        config = json.loads((path / "scenario.json").read_text(encoding="utf-8"))
        self.seed = config["seed"]
        self.events = generate(self.seed)
        self.state = json.loads((path / "decisions.json").read_text(encoding="utf-8"))
        if self.state["scenario"] != self.fingerprint(self.seed, self.events):
            raise ValueError("Scenario or renewal instructions changed")
        self.accepted: dict[str, Resolution] = {}
        for entry in self.state["rounds"]:
            self._validate(entry)
            batch = Decisions.model_validate_json(json.dumps(entry["response"]))
            self.accepted.update({r.id: r for r in batch.reviews})

    @staticmethod
    def fingerprint(seed, events):
        return digest([seed, PROMPT, [asdict(e) for e in events]])

    @classmethod
    def create(cls, path: Path, seed: int):
        if not 0 <= seed <= 2**31 - 1:
            raise ValueError("Choose a nonnegative 31-bit seed")
        path.mkdir(parents=True, exist_ok=True)
        if any(path.iterdir()):
            raise ValueError("Choose an empty experiment directory")
        save_json(path / "scenario.json", dict(seed=seed))
        save_json(path / "decisions.json", dict(scenario=cls.fingerprint(seed, generate(seed)), rounds=[]))
        return cls(path)

    def packet(self):
        month = next((e.month for e in self.events if e.id not in self.accepted), None)
        if month is None:
            return None
        previous = {}
        for e in self.events:
            if e.month >= month:
                break
            r = self.accepted[e.id]
            previous[e.household] = r.units if e.month + r.months >= month else 0
        return dict(
            month=month,
            applications=[e.public(previous.get(e.household, 0)) for e in self.events if e.month == month],
        )

    def _validate(self, entry):
        packet = self.packet()
        if not packet or entry["source"] not in ("manual", "api") or digest(packet) != entry["packet"]:
            raise ValueError("Unexpected renewal batch")
        if digest(entry["response"]) != entry["hash"]:
            raise ValueError("A stored decision changed")
        batch = Decisions.model_validate_json(json.dumps(entry["response"]))
        batch.validate_for(packet["applications"])

    def commit(self, decisions: Decisions, source: str):
        if json.loads((self.path / "decisions.json").read_text(encoding="utf-8")) != self.state:
            raise ValueError("Another session changed the reviews. Reload.")
        data = decisions.model_dump(mode="json")
        entry = dict(packet=digest(self.packet()), response=data, source=source, hash=digest(data))
        self._validate(entry)
        state = dict(self.state, rounds=[*self.state["rounds"], entry])
        save_json(self.path / "decisions.json", state)
        self.state = state
        self.accepted.update({r.id: r for r in decisions.reviews})

    def publish(self):
        packet = self.packet()
        visible = dict(instructions=PROMPT, **packet) if packet else dict(complete=True, applications=[])
        save_json(self.path / "packet.json", visible)
        return packet

    def run(self, planner: Planner):
        while planner.calls < planner.settings.max_calls and (packet := self.packet()):
            self.commit(planner.request(PROMPT, packet, Decisions), "api")
