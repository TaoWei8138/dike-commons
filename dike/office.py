"""Execute each stage under a separate role using the same sealed inputs."""

from __future__ import annotations

from dataclasses import dataclass, field
from random import Random, SystemRandom

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dike.org import (
    Accountability,
    Action,
    Agent,
    Authority,
    Capability,
    CapabilityContext,
    CapabilityManifest,
    Charter,
    Decision,
    Governance,
    Identity,
    InMemoryLedger,
    Invariant,
    Organization,
    OrgEntityType,
    Outcome,
    Policy,
    Role,
)
from dike.org.invariants import check_actor_authority, check_no_implicit_denial

from .allocation import Assignment, Intake, verify
from .council import Comparison, Council
from .delegation import Delegation
from .incentives import Rules
from .rounds import (
    Balance,
    EvidenceChannel,
    Inspection,
    Plan,
    Result,
    allocate,
    confirmed,
    inventory,
    settle,
)


class Commons(BaseModel):
    """Governance and operational state with a separate public summary."""

    model_config = ConfigDict(extra="forbid")
    council: Council
    rules: Rules = Rules()
    balance: Balance = Balance()
    history: list[dict] = Field(default_factory=list)

    @model_validator(mode="after")
    def same_period(self) -> "Commons":
        if self.council.period != self.balance.period or len(self.history) != self.balance.period:
            raise ValueError("The voting and settlement periods disagree")
        return self

    def public(self, member: str | None = None) -> dict:
        return {**self.council.public(member), "history": self.history, "rules": self.rules.model_dump()}


# 角色、决策权、问责指标。权限和指标实际用于每一步校验，空批次无需调用外部渠道。
_DUTIES = {
    "verify": ("intake", "verify_eligibility", "eligible"),
    "plan": ("allocator", "rank_applications", "orders"),
    "reserve": ("controller", "authorize_budget", "reserved"),
    "receipts": ("field", "seal_evidence", "paired_receipts"),
    "audit": ("inspector", "sample_deliveries", "sampled"),
    "settle": ("treasury", "settle_evidence", "fees_paid"),
    "review": ("secretariat", "close_period", "version_next"),
}


@dataclass
class _Round:
    state: Commons
    batch: Intake
    channel: EvidenceChannel
    rng: Random
    stage: str = "verify"
    lottery: list[str] = field(default_factory=list)
    plan: Plan | None = None
    comparison: Comparison | None = None
    previews: dict[str, dict] = field(default_factory=dict)
    observation: dict | None = None
    rollback: Comparison | None = None
    reserved: int | None = None
    acknowledged: frozenset[str] = frozenset()
    sample: tuple[Assignment, ...] = ()
    checks: tuple[Inspection, ...] = ()
    result: Result | None = None
    version: int = 0
    delegation: Delegation | None = None

    def verify(self) -> int:
        inventory(self.state.balance, self.batch)
        self.lottery = sorted(verify(self.batch)[0])
        self.rng.shuffle(self.lottery)
        self.stage = "plan"
        return len(self.lottery)

    def _allocate(self, policy) -> Plan:
        return allocate(self.state.balance, self.batch, self.state.rules, self.lottery, policy)

    def _dispatch(self, policy) -> Plan:
        if self.delegation is None:
            return self._allocate(policy)
        council = self.state.council
        if council.phase == "trial" or council.probation_baseline():
            raise ValueError("Use the reference rule during trials and probation")
        sealed, plan = self.delegation.resolve(self.state.balance, self.state.rules, self.lottery, policy)
        if sealed != self.batch:
            raise ValueError("Purchases do not match the verified proposal")
        return plan

    def propose_plan(self) -> int:
        council = self.state.council
        self.version = council.active.version
        self.plan = self._dispatch(council.active.policy)
        old = council.probation_baseline()
        if old:
            baseline = self._allocate(old.policy)
            check = Comparison.compare(baseline, self.plan)
            reason = check.violation(old.policy.procedure)
            self.observation = {
                "previous": old.version,
                "candidate": self.version,
                "proposal": council.active.proposal,
                "comparison": check.model_dump(),
                "restored_for": reason,
            }
            if reason:
                # 发出物资前撤回。当前依赖被撤版本的议案失效，历史仍保留。
                self.rollback = check
                self.plan = baseline
                self.version = len(council.versions)
        if not self.rollback:
            if council.phase == "trial":
                challenger = self._allocate(council.proposals[council.finalist].policy)
                self.comparison = Comparison.compare(self.plan, challenger)
        self.stage = "reserve"
        return len(self.plan.orders)

    def authorize(self) -> int:
        # 用原始封单重算，不能通过改派单、换顺位、私降核查比例或改变预算取得授权。
        council = self.state.council
        effective = council.probation_baseline() if self.rollback else council.active
        if self.plan != self._dispatch(effective.policy):
            raise ValueError("Dispatch conflicts with the approved rule")
        terms = self.plan.contract
        if terms and (not terms.safe or terms.reserve > self.plan.budget):
            raise ValueError("Incentive or budget constraint failed")
        self.reserved = terms.reserve if terms else 0
        self.stage = "receipts" if terms else "settle"
        return self.reserved

    def receipts(self) -> int:
        try:
            reports = self.channel.receipts(self.batch.period, self.plan.orders, self.plan.contract)
        except TimeoutError:
            reports = ()
        self.acknowledged = confirmed(self.plan, tuple(reports))
        self.stage = "audit"
        return len(self.acknowledged)

    def audit(self) -> int:
        # 抽查覆盖所有已派单，且只能在封存回执后揭晓。不能用漏报来缩小抽样分母。
        self.sample = tuple(self.rng.sample(self.plan.orders, self.plan.contract.audits))
        try:
            self.checks = tuple(self.channel.inspect(self.batch.period, self.sample))
        except TimeoutError:
            self.checks = ()
        self.stage = "settle"
        return len(self.sample)

    def settle(self) -> int:
        self.result = settle(
            self.state.balance,
            self.batch,
            self.state.rules,
            self.plan,
            self.acknowledged,
            self.sample,
            self.checks,
        )
        self.stage = "review"
        return self.result.fee_paid

    def review(self) -> int:
        council = self.state.council
        if self.rollback:
            council.restore(self.rollback)
        else:
            sealing = council.phase == "draft" and council.remaining == 1
            council.close_period(self.batch.period, self.comparison)
            if sealing and council.phase == "vote":
                baseline = self._allocate(council.active.policy) if self.delegation else self.plan
                for p in council.candidates:
                    self.previews[p.id] = Comparison.compare(baseline, self._allocate(p.policy)).model_dump()
        self.stage = "closed"
        return council.active.version


def _reconciled(org: Organization) -> tuple[bool, dict]:
    r = org.app_state
    outcome = r.result
    if outcome is None:
        return False, {"error": "no settlement"}
    amounts = outcome.fee_paid + outcome.audit_spend
    ok = (
        r.stage == "closed"
        and outcome.balance.period == r.state.council.period == r.batch.period
        and len(outcome.deliveries)
        == len({d.order.kit for d in outcome.deliveries})
        == len({d.order.household for d in outcome.deliveries})
        and all(not d.payable or d.order.kit in r.acknowledged for d in outcome.deliveries)
        and amounts + outcome.released == r.reserved
        and 0 <= amounts <= r.reserved <= r.plan.budget
        and outcome.balance.available + amounts == r.plan.budget
        and r.plan.budget + r.plan.procurement == r.state.balance.available + r.batch.grant
        and outcome.balance.purchases - r.state.balance.purchases == r.plan.procurement
    )
    return ok, {"reserved": r.reserved, "spent": amounts, "period": r.batch.period}


def _gate(action, context) -> Decision:
    org = context.org_state["_org"]
    r = org.app_state
    if r.stage not in _DUTIES or action.capability != "relief." + r.stage or action.input:
        return Decision.DENY
    actor, right, _ = _DUTIES[r.stage]
    agent = org.agents.get(action.actor)
    if (
        not agent
        or agent.role != actor
        or action.actor != actor
        or right not in org.roles[actor].decision_rights
    ):
        return Decision.DENY
    if r.stage in ("receipts", "settle"):
        limit = org.roles[actor].authority.spend_limit
        if r.reserved is None or limit is None or not 0 <= r.reserved <= limit:
            return Decision.DENY
    return Decision.PERMIT


class _Duty(Capability):
    def __init__(self, stage: str) -> None:
        self.stage = stage
        self.metric = _DUTIES[stage][2]
        self.measured = []

    def manifest(self) -> CapabilityManifest:
        return CapabilityManifest(
            name=f"relief.{self.stage}", description=_DUTIES[self.stage][1], metrics=[self.metric]
        )

    def execute(self, action_input: dict, ctx: CapabilityContext) -> dict:
        method = {"plan": "propose_plan", "reserve": "authorize"}.get(self.stage, self.stage)
        value = getattr(ctx.app_state, method)()
        self.measured = [Outcome(metric=self.metric, value=value, subject=ctx.caller)]
        return {"period": ctx.app_state.batch.period, self.metric: value}

    def metrics(self) -> list[Outcome]:
        return list(self.measured)


def _organization(r: _Round) -> Organization:
    charter = Charter(
        mission="Allocate aid under the adopted rules and reconcile stock, deliveries and funds",
        invariants=[
            Invariant(id="actor_authority", statement="Separate duties", checker=check_actor_authority),
            Invariant(id="no_implicit_denial", statement="Record denials", checker=check_no_implicit_denial),
            Invariant(
                id="round_reconciled",
                statement="Authorize dispatches and reconcile each delivery",
                checker=_reconciled,
            ),
        ],
    )
    org = Organization(
        identity=Identity(id="relief", name="Dike Commons", kind=OrgEntityType.ORGANIZATION),
        charter=charter,
        ledger=InMemoryLedger(),
        app_state=r,
        governance=Governance(policies=[Policy("separation_and_order", _gate)]),
    )
    for stage, (role, right, metric) in _DUTIES.items():
        duty = _Duty(stage)
        limit = r.state.balance.available + r.batch.grant if stage in ("receipts", "settle") else 0
        org.register_capability(duty)
        org.define_role(
            Role(
                identity=Identity(id=role, name=role, kind=OrgEntityType.ROLE),
                authority=Authority(permitted_capabilities=[duty.name], spend_limit=limit),
                accountability=Accountability(metrics=[metric]),
                decision_rights=[right],
            )
        )
        org.onboard_agent(Agent(identity=Identity(id=role, name=role, kind=OrgEntityType.AGENT), role=role))
    return org


def advance(
    state: Commons,
    batch: Intake,
    channel: EvidenceChannel,
    *,
    rehearsal_rng: Random | None = None,
    delegation: Delegation | None = None,
) -> tuple[Commons, Result]:
    """Consume one verified batch. A reproducible random generator is for simulations only."""
    r = _Round(
        state.model_copy(deep=True), batch, channel, rehearsal_rng or SystemRandom(), delegation=delegation
    )
    org = _organization(r)
    actions = []
    while r.stage != "closed":
        stage = r.stage
        actor = _DUTIES[stage][0]
        result = org.act(Action(actor=actor, capability=f"relief.{stage}"))
        if not result["permitted"]:
            raise PermissionError(f"Governance denied {stage}")
        if not all(m in result["result"] for m in org.roles[actor].accountability.metrics):
            raise ValueError(f"Missing accountability metric for {actor}")
        actions.append({"stage": stage, "role": actor, **result["result"]})
    enforced = org.enforce_charter(repair=False)
    if not enforced["check"]["passed"]:
        raise ValueError("Reconciliation failed, no changes saved")
    r.state.balance = r.result.balance
    r.state.history.append(
        {
            **r.result.public(),
            "version": r.version,
            "previews": r.previews,
            "observation": r.observation,
            "actions": actions,
            "invariants": enforced["check"]["n_passed"],
        }
    )
    return r.state, r.result
