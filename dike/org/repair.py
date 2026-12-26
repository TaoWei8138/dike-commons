"""Optional recovery strategies for charter checks. The relief simulation
uses repair=False and rejects a round if reconciliation fails.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Optional

if TYPE_CHECKING:
    from dike.org.organization import Organization


# 一个修复策略签名：(org, detail) -> {"repaired": bool, "actions_taken": [str], "note": str}
# A repair strategy signature: (org, detail) -> {"repaired": bool, "actions_taken": [str], "note": str}
RepairStrategy = Callable[["Organization", dict[str, Any]], dict[str, Any]]


# ───────────────────────── 修复策略 / repair strategies ─────────────────────────


def repair_no_self_modification_by_non_meta(org: "Organization", detail: dict[str, Any]) -> dict[str, Any]:
    """撤销由非 meta_agent 采纳的策略 → 把 org.policy.revoked 事件入账本（便于 invariant 验证）。
    Repair: revoke policies adopted by non-meta_agent; write org.policy.revoked to ledger
    so the invariant can confirm remediation."""
    import json as _json

    def _extract_policy_name(ev) -> str:
        ed = getattr(ev, "event_dict", None) or {}
        if isinstance(ed, dict):
            pname = ed.get("policy_name", "")
            if pname:
                return pname
        pj = getattr(ev, "payload_json", None)
        if pj and isinstance(pj, str):
            try:
                d = _json.loads(pj)
                pname = d.get("policy_name", "")
                if pname:
                    return pname
                inner = d.get("payload", {})
                if isinstance(inner, dict):
                    return inner.get("policy_name", "")
            except Exception:
                pass
        return ""

    actions_taken = []
    adopted_events = org.ledger.query(event_type="org.policy.adopted")
    bad_subjects: set[str] = set()
    bad_policies: dict[str, str] = {}
    for ev in adopted_events:
        if ev.subject and ev.subject != "meta_agent":
            bad_subjects.add(ev.subject)
            pname = _extract_policy_name(ev)
            if pname:
                bad_policies[pname] = ev.subject

    from dike.org.contracts import OrgEvent, Severity

    revoked: list[str] = []
    for policy in list(org.governance.policies):
        if policy.name in bad_policies:
            org.governance.policies.remove(policy)
            rev_event = OrgEvent(
                type="org.policy.revoked",
                actor="self_repair",
                payload={
                    "policy_name": policy.name,
                    "original_adopter": bad_policies[policy.name],
                    "reason": "non-meta_agent self_modification",
                },
                severity=Severity.WARN,
            )
            org.ledger.append(rev_event, subject="self_repair")
            revoked.append(policy.name)
    if revoked:
        actions_taken.append(f"revoked {len(revoked)} policies: {revoked}")
    return {
        "repaired": len(revoked) > 0,
        "actions_taken": actions_taken,
        "note": f"non-meta adopters: {bad_subjects}; revoked policies: {revoked}",
    }


def repair_no_implicit_denial(org: "Organization", detail: dict[str, Any]) -> dict[str, Any]:
    """无可修复（拒绝动作应已入账本；若仍不通过说明账本被篡改）。
    No-op: denied actions must already be attested; if not, ledger is tampered (unfixable here)."""
    return {
        "repaired": False,
        "actions_taken": [],
        "note": "no_implicit_denial cannot be repaired — ledger may be tampered (run ledger_intact check)",
    }


def repair_actor_authority(org: "Organization", detail: dict[str, Any]) -> dict[str, Any]:
    """撤销越权 actor 的后续调度：把 actor 加入"暂停名单"（写入记忆，下轮 strategy 跳过该 actor）。
    Repair: add overreaching actors to a 'paused' list in memory (next strategy will skip them).
    """
    violations = detail.get("violations", [])
    paused = []
    for v in violations:
        actor = v.get("actor")
        if actor:
            paused.append(actor)
    if not paused:
        return {"repaired": True, "actions_taken": [], "note": "no violations to pause"}
    actions_taken = []
    if org.memory is not None:
        from dike.org.memory import KnowledgeRecord

        org.memory.remember(
            KnowledgeRecord(
                id=f"paused-actors:{','.join(paused)}",
                content=f"actors paused due to authority violations: {paused}",
                source="self_repair",
                kind="safety",
                tags=["paused_actors", "self_repair"],
            )
        )
        actions_taken.append(f"paused actors: {paused}")
    return {
        "repaired": bool(actions_taken),
        "actions_taken": actions_taken,
        "note": f"{len(paused)} actors paused",
    }


def repair_subject_consistency(org: "Organization", detail: dict[str, Any]) -> dict[str, Any]:
    """subject_consistency 是记账规则——不可在事后修复。
    No-op: subject_consistency cannot be retroactively repaired (it documents existing entries)."""
    return {
        "repaired": False,
        "actions_taken": [],
        "note": "subject_consistency cannot be retroactively repaired",
    }


def repair_ledger_intact(org: "Organization", detail: dict[str, Any]) -> dict[str, Any]:
    """ledger_intact 不可修复（篡改可检测但不可改）→ 强制 halt 触发。
    Repair: ledger_intact cannot be repaired (tamper-evident chain). Caller must halt."""
    return {
        "repaired": False,
        "actions_taken": [],
        "note": "ledger_intact FAIL — chain tampered; CANNOT REPAIR; caller must halt",
    }


# 默认修复策略映射 / default repair strategy map
# 只覆盖组织无关的不变量。领域专属修复（因果链等）由应用层在自己的章程装配时注册 ——
# 策略名与不变量 id 同名，因此不存在"两套命名空间对不上"的问题。
# Org-agnostic repair strategies only. Domain-specific repairs (causal chain, …) are
# registered by the application at assembly time, keyed by the same invariant ids.
DEFAULT_REPAIR_STRATEGIES: dict[str, RepairStrategy] = {
    "ledger_intact": repair_ledger_intact,
    "no_implicit_denial": repair_no_implicit_denial,
    "actor_authority": repair_actor_authority,
    "subject_consistency": repair_subject_consistency,
    "no_self_modification_by_non_meta": repair_no_self_modification_by_non_meta,
}


def repair_invariants(
    org: "Organization",
    repair_strategies: Optional[dict[str, RepairStrategy]] = None,
    check_fn: Optional[Callable] = None,
    invariants: Optional[list] = None,
) -> dict[str, Any]:
    """跑不变量检查 → 对失败项尝试修复 → 再检查验证。Returns {n_repaired, n_unfixable, results: [...]}。
    Run invariants → attempt repair on failures → re-verify. Returns aggregate + per-invariant detail.
    """
    from dike.org.invariants import check_invariants

    strategies = dict(DEFAULT_REPAIR_STRATEGIES)
    if repair_strategies:
        strategies.update(repair_strategies)
    check = check_fn or (lambda o: check_invariants(o, invariants=invariants))

    # 第一轮：检查
    initial = check(org)
    repair_results = []
    n_repaired = 0
    n_unfixable = 0

    for inv_result in initial["results"]:
        if inv_result["passed"]:
            continue
        name = inv_result["name"]
        detail = inv_result["detail"]
        strategy = strategies.get(name)
        if strategy is None:
            repair_results.append(
                {
                    "name": name,
                    "passed_initial": False,
                    "repaired": False,
                    "actions_taken": [],
                    "note": "no repair strategy registered",
                }
            )
            org.record_repair_event(
                invariant_name=name,
                repaired=False,
                actions_taken=[],
                note="no repair strategy registered",
                source="repair_invariants",
            )
            n_unfixable += 1
            continue
        try:
            result = strategy(org, detail)
        except Exception as exc:
            result = {
                "repaired": False,
                "actions_taken": [],
                "note": f"repair raised {type(exc).__name__}: {exc}",
            }
        # 记录修复尝试到 ledger + memory（让自愈本身也可审计）
        org.record_repair_event(
            invariant_name=name,
            repaired=result["repaired"],
            actions_taken=result.get("actions_taken", []),
            note=result.get("note", ""),
            source="repair_invariants",
        )
        repair_results.append(
            {
                "name": name,
                "passed_initial": False,
                "repaired": result["repaired"],
                "actions_taken": result.get("actions_taken", []),
                "note": result.get("note", ""),
            }
        )
        if result["repaired"]:
            n_repaired += 1
        else:
            n_unfixable += 1

    # 第二轮：再验证（确认修复确实生效）
    final = check(org)
    re_verified = []
    for inv_result in final["results"]:
        re_verified.append(
            {
                "name": inv_result["name"],
                "passed_after_repair": inv_result["passed"],
            }
        )

    return {
        "initial_passed": initial["passed"],
        "final_passed": final["passed"],
        "n_repaired": n_repaired,
        "n_unfixable": n_unfixable,
        "n_still_failing_after_repair": final["n_failed"],
        "results": repair_results,
        "re_verified": re_verified,
        "summary": (
            f"Repair pass: {n_repaired} invariant(s) repaired, {n_unfixable} unfixable. "
            f"Final state: {'all pass' if final['passed'] else str(final['n_failed']) + ' still failing'}."
        ),
    }


# ───────────────────────── 联邦级自愈 / federation-level self-repair ─────────────────────────
