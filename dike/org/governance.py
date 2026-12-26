"""
org/governance.py — 制度化决策 (Institutional decision-making)

治理回答"组织如何做决定"。它是**可替换的子系统**：不同组织可用单决、投票、
优化器、或人工把关。策略 (Policy) 是声明式的，可被未来的 Agent 改写，从而让
组织**演进自身**。职权边界 (Authority) 在 role.py 中定义，治理在此之上加判断。

Governance answers "how does the organization decide." It is a *replaceable subsystem*:
different orgs may use single-decider, voting, optimization, or human gates. Policies are
declarative and may be rewritten by future Agents, letting the organization *evolve itself*.
Authority boundaries live in role.py; governance layers judgment on top.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field


class Decision(str, Enum):
    """治理对一个提议动作的裁决。A governance verdict on a proposed action."""

    PERMIT = "permit"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class Action(BaseModel):
    """一个提议中的组织动作：谁、调用何能力、输入为何、(可选)主张何种职权。
    A proposed organizational action: who, invoking which capability, with what input,
    and (optionally) under what claimed authority scope."""

    actor: str = ""  # 发起者的 Identity.id（agent 或 role）；自主运行时由 runner 填入
    capability: str  # 要调用的能力名
    authority: Optional[str] = None  # 主张的职权范围 (claimed authority scope)
    input: dict[str, Any] = Field(default_factory=dict)
    justification: Optional[str] = None  # 人类/Agent 给出的理由 (rationale, for auditability)


class GovernanceDecision(BaseModel):
    """治理对 Action 的完整裁决。A full governance verdict on an Action."""

    decision: Decision
    reason: str
    approver: Optional[str] = None
    policy_refs: list[str] = Field(default_factory=list)


class GovernanceContext(BaseModel):
    """治理求值上下文：当前组织状态、相关历史等。未来可扩展为携带内存检索结果。
    Evaluation context: current org state, relevant history, etc. Extensible to carry
    memory-retrieval results for richer decisions."""

    org_state: dict[str, Any] = Field(default_factory=dict)
    recent_events: list[dict[str, Any]] = Field(default_factory=list)
    model_config = {"arbitrary_types_allowed": True}


# 策略谓词：(action, context) -> Decision | None 。None 表示弃权 (abstain)。
PolicyPredicate = Callable[["Action", GovernanceContext], Optional[Decision]]


class Policy:
    """声明式策略：对一个提议动作求值，返回 许可/拒绝/需审批（或弃权）。
    Declarative policy: evaluates a proposed action, returning permit/deny/require_approval
    (or abstaining with None). 未来优化型 Agent 可改写策略以演进组织。"""

    def __init__(
        self,
        name: str,
        evaluate: PolicyPredicate,
        description: str = "",
    ) -> None:
        self.name = name
        self.evaluate = evaluate
        self.description = description


class DecisionMechanism(ABC):
    """决策机制抽象 —— 可替换治理的核心。Abstract decision mechanism (replaceable governance)."""

    @abstractmethod
    def decide(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        """在所有策略都未否决时，给出最终裁决。"""


class AlwaysPermit(DecisionMechanism):
    """默认机制：无策略否决即放行。Default mechanism: permit unless a policy denies."""

    def decide(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        return GovernanceDecision(decision=Decision.PERMIT, reason="no restrictions")


class SingleDecider(DecisionMechanism):
    """单决机制：仅指定决断者可自主行动，其余需其审批。
    Single-decider: only the named decider may act autonomously; others need approval."""

    def __init__(self, decider_id: str) -> None:
        self.decider_id = decider_id

    def decide(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        if action.actor == self.decider_id:
            return GovernanceDecision(
                decision=Decision.PERMIT,
                reason=f"single decider '{self.decider_id}' self-authorized",
                policy_refs=["single_decider"],
            )
        return GovernanceDecision(
            decision=Decision.REQUIRE_APPROVAL,
            reason=f"requires approval by '{self.decider_id}'",
            approver=self.decider_id,
            policy_refs=["single_decider"],
        )


class VoteMechanism(DecisionMechanism):
    """k-of-n 投票机制：动作须携带足额的事先审批（action.input["_approvals"]: list[str]），
    来自 voters 集合的达到 threshold 票才放行；否则需进一步审批。
    k-of-n voting: an action must carry enough prior approvals
    (action.input['_approvals']: list[str]) from the voters set, meeting threshold."""

    def __init__(self, voters: list[str], threshold: int, name: str = "vote") -> None:
        self.voters = set(voters)
        self.threshold = threshold
        self.name = name

    def decide(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        approvals = action.input.get("_approvals", []) or []
        valid = [a for a in approvals if a in self.voters]
        if len(set(valid)) >= self.threshold:
            return GovernanceDecision(
                decision=Decision.PERMIT,
                reason=f"{len(set(valid))}/{len(self.voters)} approvals met threshold {self.threshold}",
                policy_refs=[self.name],
            )
        return GovernanceDecision(
            decision=Decision.REQUIRE_APPROVAL,
            reason=f"needs {self.threshold} approvals from {sorted(self.voters)}, got {len(set(valid))}",
            policy_refs=[self.name],
        )


class HumanGate(DecisionMechanism):
    """人工把关机制：高 stakes 动作须由指定审批人显式放行
    （action.input["_human_approved_by"] == approver_id）。
    Human gate: high-stakes actions require explicit approval by a named human/approver."""

    def __init__(self, approver_id: str, name: str = "human_gate") -> None:
        self.approver_id = approver_id
        self.name = name

    def decide(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        if action.input.get("_human_approved_by") == self.approver_id:
            return GovernanceDecision(
                decision=Decision.PERMIT,
                reason=f"human-approved by '{self.approver_id}'",
                approver=self.approver_id,
                policy_refs=[self.name],
            )
        return GovernanceDecision(
            decision=Decision.REQUIRE_APPROVAL,
            reason=f"requires human approval by '{self.approver_id}'",
            approver=self.approver_id,
            policy_refs=[self.name],
        )


class Governance:
    """治理编排器：先过策略，再交决策机制裁决。
    Governance orchestrator: policies first, then the decision mechanism.
    组织通过它把"规则"与"谁说了算"组合成可替换的决策制度。"""

    def __init__(
        self,
        policies: Optional[list[Policy]] = None,
        mechanism: Optional[DecisionMechanism] = None,
    ) -> None:
        self.policies: list[Policy] = policies or []
        self.mechanism: DecisionMechanism = mechanism or AlwaysPermit()

    def add_policy(self, policy: Policy) -> "Governance":
        # 去重：同名策略不重复添加（同一治理约束只装一份）
        if any(p.name == policy.name for p in self.policies):
            return self
        self.policies.append(policy)
        return self

    def evaluate(self, action: Action, context: GovernanceContext) -> GovernanceDecision:
        for policy in self.policies:
            verdict = policy.evaluate(action, context)
            if verdict is None:
                continue
            if verdict == Decision.DENY:
                return GovernanceDecision(
                    decision=Decision.DENY,
                    reason=f"policy '{policy.name}' denied the action",
                    policy_refs=[policy.name],
                )
            if verdict == Decision.REQUIRE_APPROVAL:
                return GovernanceDecision(
                    decision=Decision.REQUIRE_APPROVAL,
                    reason=f"policy '{policy.name}' requires approval",
                    policy_refs=[policy.name],
                )
        return self.mechanism.decide(action, context)
