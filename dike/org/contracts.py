"""
org/contracts.py — 自主组织的原子契约 (Atomic contracts of an autonomous organization)

本模块定义组织层的通用值对象与枚举。所有内容均为"组织无关" (organization-agnostic)：
不包含任何慈善专属概念。"Charity" 只是第一个应用，而非终点。

This module defines organization-level value objects and enums. Everything here is
organization-agnostic: no charity-specific concepts. "Charity" is the first application,
not the final destination. Every capability should be reusable for research institutes,
foundations, open-source communities, companies, or governments.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field


class OrgEntityType(str, Enum):
    """组织实体的种类。The kind of organizational entity."""

    ORGANIZATION = "organization"
    CAPABILITY = "capability"
    ROLE = "role"
    AGENT = "agent"
    HUMAN = "human"
    POLICY = "policy"


class Identity(BaseModel):
    """稳定身份：id + 名称 + 种类。一个组织、岗位、成员或能力都有自己的身份。
    A stable identity: id + name + kind. Every org, role, agent, or capability has one."""

    id: str
    name: str
    kind: OrgEntityType


class Severity(str, Enum):
    INFO = "info"
    WARN = "warn"
    CRITICAL = "critical"


class Outcome(BaseModel):
    """一个可度量的组织结果 —— 用于问责 (accountability) 与自我改进 (self-improvement)。
    A measurable organizational result — used for accountability and self-improvement.
    未来优化型 Agent 将消费这些度量来改进组织本身。"""

    metric: str
    value: float
    unit: str = "count"
    target: Optional[float] = None
    timestamp: float = Field(default_factory=time.time)
    subject: Optional[str] = None  # 这条度量关于谁/什么 (who/what this outcome is about)


class OrgEvent(BaseModel):
    """组织可观测事件。每个有后果的动作都会产生事件，并被账本存证。
    An observable organizational event. Every consequential action emits one,
    and it is attested in the immutable ledger."""

    type: str
    actor: str  # 发起动作的 Identity.id
    payload: dict[str, Any] = Field(default_factory=dict)
    severity: Severity = Severity.INFO
    timestamp: float = Field(default_factory=time.time)
    ledger_ref: Optional[str] = None  # 账本中的哈希引用 (hash ref into the immutable ledger)


class InvariantScope(str, Enum):
    """不变量作用范围：单个组织，或跨组织的联邦。Invariant scope: one org, or a federation."""

    ORG = "org"
    FEDERATION = "federation"


class ViolationConsequence(str, Enum):
    """违反不变量时的组织级后果。The org-level consequence of violating an invariant.

    这是"制度有牙齿"的核心：章程不是散文，而是声明违反之后组织**实际会做什么**。
    This is the teeth of institutional design: a charter is not prose, it declares what
    the organization will *actually do* when an invariant is violated.

    - ALERT: 记录 + 发事件 + 进记忆，组织继续运转。
      Record + emit + remember; the org keeps operating.
    - REPAIR_THEN_ALERT: 先尝试自愈；自愈失败则升级为 HALT。
      Attempt self-repair; escalate to HALT if repair fails.
    - HALT: 组织停止接受一切动作，必须经显式 resume() 且复验通过才能恢复。
      The org stops accepting *any* action; recovery requires an explicit resume() with
      the invariant re-verified.
    """

    ALERT = "alert"
    REPAIR_THEN_ALERT = "repair_then_alert"
    HALT = "halt"


class Invariant(BaseModel):
    """一条不可违背的不变量 —— 章程的最小可执行单位。
    One non-negotiable invariant — the smallest executable unit of a charter.

    章程过去只是一串散文，谁也不检查；现在每条不变量都是一个**带检查器与后果的
    值对象**：statement 给人读，checker 真正验证，consequence 决定违反后组织怎么办。

    A charter used to be prose nobody checked. Now each invariant is a value object
    carrying its checker and its consequence: `statement` is for humans, `checker`
    actually verifies it, `consequence` decides what the org does on violation.

    组织无关：checker 是一个 (org) -> (passed, detail) 的可调用对象，由应用层提供实现。
    `org/` ships no default invariant set — an application declares which invariants
    its charter holds and how to verify each one. That inversion is what keeps this
    framework free of any domain vocabulary.
    """

    model_config = {"arbitrary_types_allowed": True}

    id: str
    statement: str  # 散文：这条制度为何存在（人读）
    checker: Optional[Callable[[Any], tuple[bool, dict[str, Any]]]] = None
    scope: InvariantScope = InvariantScope.ORG
    consequence: ViolationConsequence = ViolationConsequence.ALERT
    repairable: bool = False  # 能否自愈；False 时 consequence 不得低于 HALT
    tags: list[str] = Field(default_factory=list)

    def verify(self, subject: Any) -> tuple[bool, dict[str, Any]]:
        """运行本不变量的检查器。Run this invariant's checker.

        fail loud：声明了不变量却没有注册检查器，等于"写了制度却没法验证"——
        这在结构上就是欺骗，因此按违反处理（而不是静默通过）。
        A declared invariant with no registered checker is institutional fraud: it
        claims a guarantee it cannot verify. Treated as a violation, never a silent pass.
        """
        if self.checker is None:
            return False, {
                "error": "invariant_unverifiable",
                "invariant_id": self.id,
                "message": (
                    f"invariant '{self.id}' is declared in the charter but has no checker; "
                    "a guarantee that cannot be verified is not a guarantee"
                ),
            }
        return self.checker(subject)

    def effective_consequence(self) -> ViolationConsequence:
        """实际后果。不可自愈的不变量必须 halt —— 降级成"记一下继续跑"是自欺。
        The effective consequence. A non-repairable invariant MUST halt: silently
        degrading it to "log it and keep going" would make the charter decorative.
        """
        if not self.repairable and self.consequence in (
            ViolationConsequence.ALERT,
            ViolationConsequence.REPAIR_THEN_ALERT,
        ):
            return ViolationConsequence.HALT
        return self.consequence


class Charter(BaseModel):
    """组织章程：使命、价值观，以及不可违背的不变量。
    The organizational charter: mission, values, and non-negotiable invariants.
    任何组织行为不得违反不变量 —— 治理策略应当引用它们。组织演进，不变量受保护。
    No organizational action may violate the invariants — governance policies should
    reference them. The organization evolves; the invariants are protected."""

    model_config = {"arbitrary_types_allowed": True}

    mission: str
    values: list[str] = Field(default_factory=list)
    invariants: list[Invariant] = Field(default_factory=list)  # 可执行制度：每条带检查器与后果
    version: str = "0.1.0"

    def invariant_ids(self) -> list[str]:
        return [inv.id for inv in self.invariants]

    def invariant(self, invariant_id: str) -> Optional[Invariant]:
        for inv in self.invariants:
            if inv.id == invariant_id:
                return inv
        return None
