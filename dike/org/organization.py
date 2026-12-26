"""
org/organization.py — 自主组织 (The autonomous organization)

这就是"产品"本身：一个组合了 章程 + 能力 + 岗位 + 成员 + 治理 + 记忆 + 账本 +
可观测性 的可部署组织。不是单个 Agent，而是一个**机构**。任何组织（慈善、基金会、
研究所、开源社区、公司、政府……）都构建在此之上。

This is *the product*: a deployable organization composing charter + capabilities + roles +
agents + governance + memory + ledger + observability. Not a single agent, but an
**institution**. Any org (charity, foundation, research institute, open-source community,
company, government, ...) is built on top of this.

核心执行回路 / Core execution loop:
    提议动作 → 治理评估 →（许可则）能力执行 → 账本存证 → 发布事件与度量
    propose action → governance evaluates → (if permitted) capability executes →
    ledger attests → events & metrics published

对外暴露的"自我改进界面" / Self-improvement surface:
    act()          —— 执行一个治理把关下的动作
    health()       —— 组织健康度（账本完整性、能力/岗位清单、近期度量）
    self_describe()—— 对外自描述（透明度）
"""

from __future__ import annotations

from typing import Any, Optional

from dike.org.capability import Capability, CapabilityContext
from dike.org.contracts import Charter, Identity, OrgEvent, Outcome, Severity
from dike.org.governance import Action, Decision, Governance, GovernanceContext
from dike.org.ledger import Ledger
from dike.org.memory import KnowledgeStore
from dike.org.observability import EventBus
from dike.org.role import Agent, Role


class Organization:
    """Role-based dispatch and charter checks for a single aid round."""

    def __init__(
        self,
        identity: Identity,
        charter: Charter,
        ledger: Ledger,
        governance: Governance,
        memory: Optional[KnowledgeStore] = None,
        event_bus: Optional[EventBus] = None,
        app_state: Any = None,
        agent_directory: Any = None,
        repair_strategies: Optional[dict[str, Any]] = None,
    ) -> None:
        self.identity = identity
        self.charter = charter
        self.ledger = ledger
        self.governance = governance
        self.memory = memory
        self.event_bus = event_bus or EventBus()
        self.app_state = app_state  # 应用层共享状态（org 不解释）；能力经 ctx.app_state 访问
        self.agent_directory = agent_directory  # 可选：持久化成员档案（动作计数/声誉）
        # 应用层注册的领域专属修复策略（键 = 不变量 id），叠加在 org 的组织无关修复之上。
        # Domain-specific repair strategies registered by the application, keyed by
        # invariant id, layered on top of the org-agnostic ones.
        self.repair_strategies: dict[str, Any] = dict(repair_strategies or {})

        # 子系统容器（注册表/目录）
        self._capabilities: dict[str, Capability] = {}
        self.roles: dict[str, Role] = {}
        self.agents: dict[str, Agent] = {}
        self._outcomes: list[Outcome] = []
        # 治理健康时间线：snapshot_governance_score() 每次调用追加一条
        # Governance health timeline: appended by snapshot_governance_score()
        self._governance_history: list[dict[str, Any]] = []
        # 制度性停机：章程不变量被违反且后果为 halt 时，组织停止接受一切动作。
        # Institutional halt: when a charter invariant is violated with a halt consequence,
        # the org stops accepting *any* action — not just the offending one.
        self._halt: Optional[dict[str, Any]] = None
        # 跨重启以前序记录为基数，只对账实际拒绝或越权的动作。
        self._denials_expected = sum(
            len(ledger.query(event_type=t)) for t in ("action.denied", "action.unauthorized", "action.halted")
        )

    def register_capability(self, cap: Capability) -> "Organization":
        self._capabilities[cap.name] = cap
        return self

    def capability(self, name: str) -> Optional[Capability]:
        return self._capabilities.get(name)

    def capabilities(self) -> list[Capability]:
        return list(self._capabilities.values())

    def define_role(self, role: Role) -> "Organization":
        self.roles[role.identity.id] = role
        return self

    def onboard_agent(self, agent: Agent) -> "Organization":
        if agent.role not in self.roles:
            raise ValueError(f"cannot onboard '{agent.identity.id}': unknown role '{agent.role}'")
        self.agents[agent.identity.id] = agent
        return self

    def act(self, action: Action) -> dict[str, Any]:
        """提议一个动作；治理评估后执行（或不执行）。返回执行结果与治理裁决。
        Propose an action; governance evaluates, then it executes (or not)."""
        # ── 制度性停机闸门：章程不变量被违反且后果为 halt 时，组织停止接受一切动作。
        # 章程约束的是组织本身，不只是那个自动轮转的调度线程 —— 这是"制度有牙齿"与
        # "日志里有告警"的分界线。停机期间的拒绝同样入账本（拒绝不得沉默）。
        # Institutional halt gate: a halt applies to the org itself, not just its scheduler.
        if self._halt is not None:
            self._denials_expected += 1
            event = OrgEvent(
                type="action.halted",
                actor=action.actor,
                payload={
                    "reason": "organization is halted by charter invariant",
                    "invariant_id": self._halt.get("invariant_id"),
                    "capability": action.capability,
                    "hint": "resolve the violated invariant, then resume()",
                },
                severity=Severity.CRITICAL,
            )
            self.ledger.append(event, subject=action.actor)
            self._emit(event.type, action.actor, event.payload, event.severity)
            return {
                "permitted": False,
                "decision": None,
                "result": None,
                "halted": True,
                "reason": f"organization halted: invariant " f"'{self._halt.get('invariant_id')}' violated",
            }

        context = self._governance_context()
        decision = self.governance.evaluate(action, context)
        if decision.decision != Decision.PERMIT:
            self._denials_expected += 1
            # 治理拒绝：必须入账本（"拒绝 ≠ 沉默"——透明度基石）
            # Governance denial: must be ledger-attested ('denial ≠ silence' — transparency bedrock)
            denied_event = OrgEvent(
                type="action.denied",
                actor=action.actor,
                payload={"reason": decision.reason, "capability": action.capability},
                severity=Severity.WARN,
            )
            self.ledger.append(denied_event, subject=action.actor)
            self._emit(
                denied_event.type,
                denied_event.actor,
                denied_event.payload,
                denied_event.severity,
            )
            return {"permitted": False, "decision": decision.model_dump(), "result": None}

        cap = self._capabilities.get(action.capability)
        if cap is None:
            raise KeyError(f"capability '{action.capability}' is not registered")

        # 权职相符：成员所任岗位须被允许调用该能力（静态边界；治理是动态层）。
        role_ok, role_reason = self._check_role_authority(action.actor, action.capability)
        if not role_ok:
            self._denials_expected += 1
            # 职权不符：必须入账本（透明度基石：拒绝/越权不能沉默）
            # Authority mismatch: must be ledger-attested (transparency bedrock: denial/overreach cannot be silent)
            unauth_event = OrgEvent(
                type="action.unauthorized",
                actor=action.actor,
                payload={"reason": role_reason, "capability": action.capability},
                severity=Severity.WARN,
            )
            self.ledger.append(unauth_event, subject=action.actor)
            self._emit(
                unauth_event.type,
                unauth_event.actor,
                unauth_event.payload,
                unauth_event.severity,
            )
            return {
                "permitted": False,
                "decision": decision.model_dump(),
                "result": None,
                "reason": role_reason,
            }

        result = cap.execute(action.input, self._capability_context(action))

        event = OrgEvent(
            type=f"capability.{action.capability}.executed",
            actor=action.actor,
            payload={"input": action.input, "result_keys": list(result.keys())},
        )
        entry = self.ledger.append(event, subject=action.actor)
        self._emit(event.type, action.actor, {"ledger_index": entry.index, "result": result})

        if self.agent_directory is not None:
            self.agent_directory.record_action(action.actor)  # 沉淀成员行为画像

        for outcome in cap.metrics():
            self._record_outcome(outcome)

        return {
            "permitted": True,
            "decision": decision.model_dump(),
            "result": result,
            "ledger_ref": entry.payload_hash,
        }

    def enforce_charter(self, *, repair: bool = True) -> dict[str, Any]:
        """跑一遍章程不变量，并按各条声明的后果落地（记录 / 自愈 / 停机）。
        Run the charter's invariants and apply each one's declared consequence.

        这是章程与组织之间的执行回路：章程不再是声明，检查不再只是报告，
        违反的后果由声明它的那条不变量自己决定 —— 后果写在制度里，不是散落在
        调用方的 if-else 里。

        This is the enforcement loop between charter and org: the charter stops being a
        declaration, the check stops being a report, and the consequence is decided by
        the very invariant that declared it.

        Returns {check, consequence, halted, enforced: [...]}.
        """
        from dike.org.invariants import (
            check_invariants,
            highest_consequence,
            violated_invariants,
        )
        from dike.org.repair import repair_invariants

        check = check_invariants(self)
        violated = violated_invariants(check)
        enforced: list[dict[str, Any]] = []

        # repair_then_alert / 可自愈项：先尝试自愈，失败则升级
        if repair and any(v.get("repairable") for v in violated):
            rep = repair_invariants(self, repair_strategies=self.repair_strategies or None)
            for item in rep.get("results", []):
                enforced.append(
                    {
                        "name": item["name"],
                        "action": "repair",
                        "repaired": item["repaired"],
                        "note": item.get("note", ""),
                    }
                )
            if rep.get("final_passed"):
                return {
                    "check": check,
                    "consequence": None,
                    "halted": False,
                    "enforced": enforced,
                    "note": "repaired; no halt",
                }

        check = check_invariants(self)  # 复验（自愈可能改变了状态）
        violated = violated_invariants(check)
        consequence = highest_consequence(violated)

        for v in violated:
            self.record_repair_event(
                invariant_name=v["name"],
                repaired=False,
                actions_taken=[],
                note=f"charter violation; declared consequence={v['consequence']}",
                source="enforce_charter",
            )
            self._emit(
                "charter.invariant_violated",
                "charter",
                {"invariant_id": v["name"], "detail": v["detail"], "consequence": v["consequence"]},
                Severity.CRITICAL,
            )

        if consequence == "halt":
            self.halt(violated)

        return {
            "check": check,
            "consequence": consequence,
            "halted": self._halt is not None,
            "enforced": enforced,
        }

    def halt(self, violated: list[dict[str, Any]]) -> dict[str, Any]:
        """进入制度性停机：组织拒绝一切动作，直到显式 resume() 且不变量复验通过。
        Enter institutional halt: the org rejects every action until an explicit resume()
        whose re-verification passes.

        停机状态记录在组织本身（不是某个调度线程的标志），并入账本存证。
        The halt is org-level state (not a scheduler flag) and is ledger-attested.
        """
        worst = (
            max(
                violated,
                key=lambda v: ["alert", "repair_then_alert", "halt"].index(v.get("consequence", "alert")),
            )
            if violated
            else {}
        )
        self._halt = {
            "invariant_id": worst.get("name"),
            "detail": worst.get("detail", {}),
            "reason": f"charter invariant '{worst.get('name')}' violated "
            f"(consequence={worst.get('consequence')})",
        }
        self.ledger.append(
            OrgEvent(
                type="org.halted",
                actor="charter",
                payload={"invariant_id": self._halt["invariant_id"], "detail": self._halt["detail"]},
                severity=Severity.CRITICAL,
            ),
            subject="charter",
        )
        self._emit("org.halted", "charter", dict(self._halt), Severity.CRITICAL)
        return dict(self._halt)

    def health(self) -> dict[str, Any]:
        """组织健康度：章程不变量、账本完整性、能力/岗位/成员清单、近期度量。
        Organizational health: charter invariants, ledger integrity, rosters, recent metrics."""
        return {
            "identity": self.identity.model_dump(),
            "charter_invariants": [
                {
                    "id": inv.id,
                    "statement": inv.statement,
                    "consequence": inv.effective_consequence().value,
                    "repairable": inv.repairable,
                    "verifiable": inv.checker is not None,
                }
                for inv in self.charter.invariants
            ],
            "ledger_intact": self.ledger.verify(),
            "halted": self._halt is not None,
            "halt_detail": dict(self._halt) if self._halt else None,
            "capabilities": [c.name for c in self.capabilities()],
            "roles": list(self.roles),
            "agents": list(self.agents),
            "outcomes": [o.model_dump() for o in self._outcomes[-50:]],
        }

    def record_repair_event(
        self,
        invariant_name: str,
        repaired: bool,
        actions_taken: list[str],
        note: str = "",
        source: str = "manual",
    ) -> dict[str, Any]:
        """记录一次修复尝试：写入 ledger（永久）+ memory（可检索）。
        Record a repair attempt: append to ledger (permanent) + memory (retrievable).
        Returns the recorded event dict."""
        import time as _time

        from dike.org.contracts import OrgEvent, Severity
        from dike.org.memory import KnowledgeRecord

        event_payload = {
            "invariant_name": invariant_name,
            "repaired": repaired,
            "actions_taken": actions_taken,
            "note": note,
            "source": source,
            "timestamp": _time.time(),
        }
        severity = Severity.INFO if repaired else Severity.WARN
        ev = OrgEvent(
            type="org.repair.event",
            actor="self_repair",
            payload=event_payload,
            severity=severity,
        )
        try:
            self.ledger.append(ev, subject="self_repair")
        except Exception:
            pass  # ledger 写失败不应阻塞修复
        # 同步入 memory（便于按 invariant 检索）
        if self.memory is not None:
            try:
                self.memory.remember(
                    KnowledgeRecord(
                        id=f"repair_event:{invariant_name}:{int(_time.time() * 1000)}",
                        content=(
                            f"repair[{invariant_name}]: repaired={repaired}, "
                            f"actions={actions_taken}, note={note}"
                        ),
                        source=source,
                        kind="repair_history",
                        tags=[
                            "repair_history",
                            f"invariant:{invariant_name}",
                            "repaired" if repaired else "unfixable",
                        ],
                    )
                )
            except Exception:
                pass
        return event_payload

    def _check_role_authority(self, actor_id: str, capability: str) -> tuple[bool, str]:
        """校验发起者所任岗位是否被允许调用该能力。
        Verify the actor's role permits invoking the capability."""
        agent = self.agents.get(actor_id)
        if agent is None:
            return False, f"actor '{actor_id}' is not an onboarded agent"
        role = self.roles.get(agent.role)
        if role is None:
            return False, f"agent '{actor_id}' has unknown role '{agent.role}'"
        if not role.authority.can(capability):
            return False, f"role '{agent.role}' is not permitted to invoke '{capability}'"
        return True, ""

    def _governance_context(self) -> GovernanceContext:
        # 章程派生的治理策略需要在求值时访问组织本体（跑不变量检查器），
        # 因此把 org 放进 org_state。健康快照里的字段仍可被手写策略使用
        # Charter-derived policies need the org itself at evaluation time (to run invariant
        # checkers), so it travels inside org_state. Plain dict snapshots remain available
        # for hand-written policies.
        state = self.health()
        state["_org"] = self
        return GovernanceContext(org_state=state, recent_events=[])

    def _capability_context(self, action: Action) -> CapabilityContext:
        return CapabilityContext(
            organization=self,
            ledger=self.ledger,
            memory=self.memory,
            caller=action.actor,
            app_state=self.app_state,
        )

    def _emit(
        self, type_: str, actor: str, payload: dict[str, Any], severity: Severity = Severity.INFO
    ) -> None:
        self.event_bus.publish_event(OrgEvent(type=type_, actor=actor, payload=payload, severity=severity))

    def _record_outcome(self, outcome: Outcome) -> None:
        self._outcomes.append(outcome)
        self.event_bus.publish_metric(outcome)
