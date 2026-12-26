"""Run checks declared by the charter. Each returns a success flag and details.

The relief-specific checks and role definitions live in dike.office.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from dike.org.organization import Organization


# ───────────────────── 组织无关的检查器实现库 / org-agnostic checker library ─────────────────────
# 应用层在装配章程时从这里取实现，或自带自己的检查器。
# Applications pick implementations from here (or bring their own) when declaring a charter.


def check_ledger_intact(org: "Organization") -> tuple[bool, dict[str, Any]]:
    """账本不可篡改：任何时刻 verify() 必须为真。
    The ledger is tamper-evident: verify() must hold at every moment."""
    passed = bool(org.ledger.verify())
    return passed, {"n_entries": len(org.ledger.query())}


def check_no_implicit_denial(org: "Organization") -> tuple[bool, dict[str, Any]]:
    """不变量：治理拒绝动作 ≠ 沉默。每个被拒动作必须入账本。
    Invariant: governance denial ≠ silence. Every denied action must be ledger-attested.

    核对治理拒绝、越权和停机拒绝。放行不产生拒绝记录，冒名者也应留下主体标记。
    """
    denied = org.ledger.query(event_type="action.denied")
    unauthorized = org.ledger.query(event_type="action.unauthorized")
    halted = org.ledger.query(event_type="action.halted")
    records = denied + unauthorized + halted
    n_attested = len(records)

    # 每条被拒/越权存证都必须挂在某个主体上（subject 非空），否则等于无人认领的拒绝
    unattributed = [e for e in records if not getattr(e, "subject", None)]

    # 账本中记录的裁决（policy 拒绝的裁决痕迹）数量不得超过存证数：
    # 出现"裁决了但没存证"才是真正的静默失败
    n_decisions = org._denials_expected
    unaccounted = max(0, n_decisions - n_attested)

    passed = not unattributed and unaccounted == 0
    return passed, {
        "n_denied": len(denied),
        "n_unauthorized": len(unauthorized),
        "n_halted": len(halted),
        "n_denied_attested": n_attested,
        "n_attested": n_attested,
        "n_unattributed": len(unattributed),
        "n_decisions": n_decisions,
        "n_decisions_unaccounted": unaccounted,
    }


def check_actor_authority(org: "Organization") -> tuple[bool, dict[str, Any]]:
    """每个已执行动作的 actor 都被其岗位授权调用对应能力。
    Every executed action's actor was authorized by its role to invoke that capability."""
    if not org.roles:
        return True, {"n_executed": 0, "note": "no roles defined"}

    n_checked = 0
    violations: list[dict[str, Any]] = []
    for entry in org.ledger.query():
        if not entry.event_type.startswith("capability.") or not entry.event_type.endswith(".executed"):
            continue
        cap_name = entry.event_type[len("capability.") : -len(".executed")]
        actor = entry.subject
        if actor is None:
            continue
        agent = org.agents.get(actor)
        role = org.roles.get(agent.role) if agent else None
        n_checked += 1
        if agent is None:
            violations.append({"actor": actor, "capability": cap_name, "reason": "actor not onboarded"})
        elif role is None:
            violations.append({"actor": actor, "capability": cap_name, "reason": "agent role missing"})
        elif not role.authority.can(cap_name):
            violations.append({"actor": actor, "capability": cap_name, "reason": "role not permitted"})
    return not violations, {
        "n_checked": n_checked,
        "n_violations": len(violations),
        "violations": violations[:5],
    }


def check_subject_consistency(
    org: "Organization", *, linked: frozenset[int] = frozenset()
) -> tuple[bool, dict[str, Any]]:
    """除创世条目外，每条账本记录都必须能追溯到它的发起主体。
    Every ledger entry except genesis must be traceable to the actor that initiated it.

    创世条目（GENESIS / bootstrap）按定义没有发起人 —— 那是账本自身的起点，不是组织
    的行为。要求它归属给某个成员是荒谬的；把它算作"无人认领"则会让每一条新账本
    从第一秒就带着一个假告警。真正的问责起点是第一条组织动作。

    Genesis entries have no initiating actor by definition — they are the ledger's origin,
    not an organizational act. Counting them as "unattributed" would plant a false alarm in
    every freshly created ledger; real accountability starts at the org's first action.
    """
    genesis_types = {"GENESIS", "genesis", "ledger.init"}
    entries = org.ledger.query()
    unattributed = [
        e
        for e in entries
        if not getattr(e, "subject", None) and e.event_type not in genesis_types and e.index not in linked
    ]
    n_genesis = sum(1 for e in entries if e.event_type in genesis_types)
    return not unattributed, {
        "n_entries": len(entries),
        "n_genesis": n_genesis,
        "n_unattributed": len(unattributed),
        "unattributed_event_types": sorted({e.event_type for e in unattributed})[:5],
    }


def _policy_name_of(ev) -> str:
    """从事件中提取策略名（兼容 payload 直挂与嵌套两种形态）。
    Extract a policy name from an event payload (flat or nested)."""
    ed = getattr(ev, "event_dict", None) or {}
    if isinstance(ed, dict) and ed.get("policy_name"):
        return str(ed["policy_name"])
    pj = getattr(ev, "payload_json", None)
    if isinstance(pj, str) and pj:
        import json as _json

        try:
            d = _json.loads(pj)
        except Exception:
            return ""
        if d.get("policy_name"):
            return str(d["policy_name"])
        inner = d.get("payload", {})
        if isinstance(inner, dict) and inner.get("policy_name"):
            return str(inner["policy_name"])
    return ""


def check_no_self_modification_by_non_meta(org: "Organization") -> tuple[bool, dict[str, Any]]:
    """只有 meta 角色可改治理策略；被非 meta 采纳且仍生效的策略即违反。
    Only meta roles may adopt governance policies; a policy adopted by a non-meta actor
    that is *still active* is a violation.

    历史账本不可擦除，因此检查的是**当前生效**的策略：被自愈撤销过的伪造策略会通过
    —— 这条检查与 repair 层是协作关系，不是对抗关系。
    """
    revoked: set[str] = set()
    for ev in org.ledger.query(event_type="org.policy.revoked"):
        name = _policy_name_of(ev)
        if name:
            revoked.add(name)

    meta_roles = {
        role_id for role_id, role in org.roles.items() if "propose_policy_changes" in role.decision_rights
    }

    bad_active: list[str] = []
    for ev in org.ledger.query(event_type="org.policy.adopted"):
        if not ev.subject or ev.subject in meta_roles:
            continue
        name = _policy_name_of(ev)
        if name and name not in revoked and any(p.name == name for p in org.governance.policies):
            bad_active.append(name)
    return not bad_active, {
        "n_bad_active_policies": len(bad_active),
        "bad_policies": bad_active,
        "meta_roles": sorted(meta_roles),
    }


# 组织无关的检查器库 —— 章程从这里挑，也可自带实现。
# The org-agnostic checker library. A charter picks from here, or brings its own.
ORG_INVARIANT_CHECKERS: dict[str, Callable[[Any], tuple[bool, dict[str, Any]]]] = {
    "ledger_intact": check_ledger_intact,
    "no_implicit_denial": check_no_implicit_denial,
    "actor_authority": check_actor_authority,
    "subject_consistency": check_subject_consistency,
    "no_self_modification_by_non_meta": check_no_self_modification_by_non_meta,
}


# ───────────────────── 章程驱动的检查入口 / charter-driven entry points ─────────────────────


def charter_invariants(org: "Organization"):
    """组织当前生效的章程不变量（过滤出 ORG 范围）。
    The org's currently declared org-scope invariants."""
    from dike.org.contracts import InvariantScope

    return [inv for inv in org.charter.invariants if inv.scope == InvariantScope.ORG]


def check_invariants(
    org: "Organization",
    invariants: Optional[list] = None,
) -> dict[str, Any]:
    """跑章程声明的不变量，返回 {passed, n_passed, n_failed, results}。

    `invariants` 显式传入时检查给定集合；**默认只检查章程自己声明的不变量** ——
    组织为它没有承诺过的东西背书，和为它承诺了却没验证的东西一样，都是欺骗。

    Run the invariants declared by the charter. Passing `invariants` explicitly overrides
    that (used by simulation/scheduler to run a wider or narrower set).

    结果里每项带 `consequence`（该不变量违反后组织会怎样），下游的 repair / halt
    逻辑直接消费它 —— 后果写在章程里，而不是散落在调度器的 if-else 里。
    """

    if invariants is None:
        invariants = charter_invariants(org)

    results: list[dict[str, Any]] = []
    n_passed = 0
    n_failed = 0
    for inv in invariants:
        try:
            passed, detail = inv.verify(org)
        except Exception as exc:  # fail loud: 检查器崩了就当违反，不当通过
            passed = False
            detail = {"error": f"{type(exc).__name__}: {exc}"}
        results.append(
            {
                "name": inv.id,
                "passed": passed,
                "detail": detail,
                "consequence": inv.effective_consequence().value,
                "repairable": inv.repairable,
            }
        )
        if passed:
            n_passed += 1
        else:
            n_failed += 1
    return {
        "passed": n_failed == 0,
        "n_passed": n_passed,
        "n_failed": n_failed,
        "results": results,
    }


def highest_consequence(violated: list[dict[str, Any]]) -> Optional[str]:
    """一组违反中最重的后果 —— 后果不可叠加降级：halt 一旦触发就是 halt。
    The strongest consequence among violations. Consequences never downgrade each other:
    once HALT is triggered, it stands."""
    order = ["alert", "repair_then_alert", "halt"]
    worst = None
    for item in violated:
        c = item.get("consequence")
        if c is None:
            continue
        if worst is None or order.index(c) > order.index(worst):
            worst = c
    return worst


def violated_invariants(check_result: dict[str, Any]) -> list[dict[str, Any]]:
    """从检查结果中取出违反项。Extract the failed entries."""
    return [r for r in check_result.get("results", []) if not r.get("passed")]
