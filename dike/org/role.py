"""
org/role.py — 岗位与成员 (Roles and Agents)

把"岗位 (Role)"与"工作者 (Agent)"分离，是组织可替换、可演进的关键：
  - Role 定义"这份工作"：职责 (responsibilities)、职权边界 (authority)、
    问责度量 (accountability)、决策权 (decision_rights)。
  - Agent 是"填充岗位的工作者"——可以是算法、LLM 或人。换人不换岗，换岗不换组织。

Separating "Role" (the job) from "Agent" (the worker) is what makes the organization
replaceable and evolvable: swap the worker without changing the job; evolve the job
without rebuilding the org. An Agent is provider-agnostic — algorithm, LLM, or human.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from dike.org.contracts import Identity


class Authority(BaseModel):
    """职权范围：该角色被允许/禁止调用的能力，以及额度与领域边界。
    Authority scope: capabilities this role is permitted/forbidden, plus limits & bounds.
    治理在策略层叠加判断；Authority 是"岗位自带的静态边界"。"""

    permitted_capabilities: list[str] = Field(default_factory=list)
    forbidden_capabilities: list[str] = Field(default_factory=list)
    spend_limit: Optional[float] = None  # 例如可承诺资金上限 (e.g. max funds it may commit)
    scope: dict[str, Any] = Field(default_factory=dict)  # 自由格式领域边界 (free-form domain bounds)

    def can(self, capability: str) -> bool:
        """该角色是否被允许调用某能力（治理仍会再次把关）。
        Whether this role may invoke a capability (governance still gates afterwards)."""
        if capability in self.forbidden_capabilities:
            return False
        if not self.permitted_capabilities:
            return True  # 未设白名单 => 开放（治理仍把关）
        return capability in self.permitted_capabilities


class Accountability(BaseModel):
    """问责：如何度量该角色是否称职（OKR / KPI）。被未来优化型 Agent 用于评估与改进组织。
    Accountability: how we measure whether the role performs (OKR / KPI). Consumed by future
    optimizer agents to evaluate and improve the organization."""

    metrics: list[str] = Field(default_factory=list)
    targets: dict[str, float] = Field(default_factory=dict)


class Role(BaseModel):
    """组织岗位：职责 + 职权 + 问责 + 决策权。
    An organizational role: responsibilities + authority + accountability + decision rights."""

    identity: Identity
    responsibilities: list[str] = Field(default_factory=list)
    authority: Authority = Field(default_factory=Authority)
    accountability: Accountability = Field(default_factory=Accountability)
    decision_rights: list[str] = Field(default_factory=list)  # 可单方面决定的事项


class Agent(BaseModel):
    """组织成员（工作者）：填充一个岗位，携带身份与声誉，受岗位职权约束。
    A member (worker): fills a role, carries identity & reputation, bound by role authority.
    Provider-agnostic: provider ∈ {algorithm, llm, human, ...} —— 本框架不假定 LLM。"""

    identity: Identity
    role: str  # 所填充岗位的 Identity.id
    provider: str = "algorithm"  # "algorithm" | "llm" | "human" | ...
    reputation: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)
