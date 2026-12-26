"""
org/capability.py — 模块化组织能力 (Modular organizational capability)

能力是组织"能做什么"的模块单元。设计三原则：
  1. 可组合 (composable) —— 能力可依赖其他能力；
  2. 可替换 (replaceable) —— 换实现不破坏接口（如把启发式换成优化器或 ML 模型）；
  3. 可度量 (measurable) —— 每次执行产出 Outcomes，供问责与自我改进。

慈善的能力（捐赠管理、项目评估、资金分配、财务透明、审计、志愿者协调、
公共传播、影响评估、知识管理）都是此抽象的实例，而非特例。

A capability is a modular unit of "what the org can do." Three design rules:
  1. composable — a capability may depend on others;
  2. replaceable — swap the impl without breaking the interface (heuristic → optimizer → ML);
  3. measurable — each execution yields Outcomes for accountability and self-improvement.

Charity capabilities (donation management, project evaluation, fund allocation, financial
transparency, auditing, volunteer coordination, public communication, impact assessment,
knowledge management) are all *instances* of this abstraction, not special cases.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from pydantic import BaseModel, Field

from dike.org.contracts import Outcome


class CapabilityManifest(BaseModel):
    """能力自描述：名称、版本、依赖、输入/输出 schema、所产出的度量。
    Self-description: name, version, dependencies, input/output schemas, produced metrics.
    self_describe() 会聚合所有 manifest，对外提供组织能力的完整清单（透明度）。"""

    name: str
    version: str = "0.1.0"
    description: str = ""
    depends_on: list[str] = Field(default_factory=list)  # 其他能力名 (composition)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    metrics: list[str] = Field(default_factory=list)


class CapabilityContext(BaseModel):
    """能力执行上下文：可访问组织、账本、记忆，以及调用者身份（用于组合与审计）。
    Execution context: access to the org, ledger, memory, and caller identity.
    通过它实现"能力组合"（一个能力可经由 ctx.organization 调用其他能力）。"""

    organization: Optional[Any] = None  # Organization 实例（避免硬导入循环）
    ledger: Optional[Any] = None
    memory: Optional[Any] = None
    caller: Optional[str] = None
    app_state: Optional[Any] = None  # 应用层共享状态（如慈善的 CharityState）— org 不解释其内容
    model_config = {"arbitrary_types_allowed": True}


class Capability(ABC):
    """组织能力抽象 —— 可替换、可组合、可度量的组织职能单元。
    Abstract organizational capability: a replaceable, composable, measurable org function."""

    @abstractmethod
    def manifest(self) -> CapabilityManifest:
        """声明本能力的契约（供注册表/透明度使用）。"""

    @property
    def name(self) -> str:
        return self.manifest().name

    @abstractmethod
    def execute(self, action_input: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        """执行能力并返回结果字典。"""

    def metrics(self) -> list[Outcome]:
        """本能力在最近一次执行后产出的度量（默认空）。"""
        return []


class CapabilityRegistry:
    """能力注册表：注册、解析、列举。组织通过它发现并组合能力。
    Capability registry: register, resolve, list. The org discovers & composes via it.
    依赖解析（depends_on）在未来可扩展为拓扑校验/自动装配。"""

    def __init__(self) -> None:
        self._caps: dict[str, Capability] = {}

    def register(self, cap: Capability) -> Capability:
        self._caps[cap.name] = cap
        return cap

    def get(self, name: str) -> Optional[Capability]:
        return self._caps.get(name)

    def require(self, name: str) -> Capability:
        cap = self._caps.get(name)
        if cap is None:
            raise KeyError(f"capability '{name}' is not registered")
        return cap

    def all(self) -> list[Capability]:
        return list(self._caps.values())

    def manifests(self) -> list[CapabilityManifest]:
        return [c.manifest() for c in self._caps.values()]
