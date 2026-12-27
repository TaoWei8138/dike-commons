"""Small pilot ballots. The research council remains a separate multi-seat experiment."""

from collections import Counter

from ..continuity import Grant, Inflow, dispatch, strategies
from ..policy import ContinuityPolicy
from .models import Proposal, allowed, require

OPTIONS = {
    "urgent_entry_pct": ("新急户首份优先比例", "First-parcel share for new urgent cases"),
    "reserve_pct": ("新到账资金的备款上限", "Maximum share of new funds to set aside"),
}


def announce(s, zh, en):
    for member in s.members:
        s.notify(member, zh, en)


def propose(s, who, title, reason, field, value):
    require(field in OPTIONS and 0 <= value <= 100)
    original = getattr(s.policy.continuity, field)
    require(value != original, "请修改当前比例。", "Choose a different percentage.")
    require(
        not any(p.author == who and p.phase in ("open", "confirm") for p in s.proposals.values()),
        "你已有一项进行中的提案。",
        "You already have an active proposal.",
    )
    p = Proposal(
        author=who,
        title=title,
        reason=reason,
        field=field,
        value=value,
        original=original,
        opened=s.period,
        version=s.version,
    )
    s.proposals[p.id] = p
    announce(s, "有新的社区提案，可参与讨论和表决。", "New community proposal open for discussion and votes.")
    return p


def counts(p):
    ballots = p.confirmed if p.trial and p.phase != "protected" else p.votes
    size = Counter(p.eligible.values())
    yes = Counter(p.eligible[m] for m, a in ballots.items() if a)
    return {group: (yes[group], number) for group, number in size.items()}


def compare(current, trial):
    """A fixed, equal-receipt stress example. It never spends an actual user's gift."""
    a = Grant("A", "N100", 3, 3, False, "fund")
    b = Grant("B", "N101", 2, 3, False, "fund")
    c = Grant("C", "N102", 1, 2, True, "fund")
    inputs = [({"A": a, "B": b}, {}, []), ({"A": a, "B": b, "C": c}, {}, []), ({"A": a, "B": b}, {}, [])]
    results = []
    for q in (4, 6):
        flows = [Inflow(i, 0, 0, n, 0, (), ()) for i, n in enumerate((q, 1, 0), 1)]

        def outcome(rule):
            ledger = dispatch(inputs, flows, strategies(rule)["chosen"], 33)
            return dict(
                served=sum(bool(n) for row in ledger for n in row["given"].values()),
                urgent=ledger[1]["given"]["C"],
                backed=len(ledger[0]["committed"]),
            )

        results.append(dict(cash=q + 1, base=outcome(current), trial=outcome(trial)))
    return results


def vote(s, who, key, stage, yes):
    p = s.proposals.get(key)
    require(
        p and p.phase == stage and stage in ("open", "confirm") and p.version == s.version,
        "阶段已变化，请重新查看提案。",
        "The voting phase changed. Please review again.",
    )
    if not p.eligible:
        require(
            len({role for m, role in s.members.items() if not m.startswith("sim:")}) >= 3,
            "至少三个角色加入后才能开始投票。",
            "At least three roles must join to vote.",
        )
        p.eligible = {m: role for m, role in s.members.items() if not m.startswith("sim:")}
    allowed(who in p.eligible)
    ballots = p.votes if stage == "open" else p.confirmed
    ballots[who] = yes
    procedure = s.policy.procedure
    if not all(100 * y >= procedure.support_pct * n for y, n in counts(p).values()):
        if len(ballots) == len(p.eligible):
            p.phase = "closed"
            announce(
                s, "提案未达到各组门槛，原规则继续有效。", "Threshold missed. Existing rules stay in effect."
            )
        return
    changed = ContinuityPolicy.model_validate(s.policy.continuity.model_dump() | {p.field: p.value})
    if stage == "open":
        p.trial = compare(s.policy.continuity, changed)
        if any(
            r["trial"]["served"] * 100 < r["base"]["served"] * procedure.coverage_floor
            or r["trial"]["urgent"] < r["base"]["urgent"]
            for r in p.trial
        ):
            p.phase = "protected"
            announce(
                s, "试行触发覆盖保护，提案未生效。", "Trial failed a coverage safeguard. Proposal stopped."
            )
        else:
            p.phase = "confirm"
            announce(
                s,
                "提案已完成对照试行，请查看结果并重新表决。",
                "Trial complete. Review the comparison and vote again.",
            )
        return
    s.version += 1
    s.policy = s.policy.model_copy(update={"continuity": changed})
    s.log(
        "adopted",
        title=p.title,
        field=p.field,
        old=p.original,
        value=p.value,
        trial=p.trial,
        votes=counts(p),
        proposal=p.id,
    )
    p.phase = "adopted"
    for other in s.proposals.values():
        if other.phase in ("open", "confirm"):
            other.phase = "outdated"
    announce(
        s,
        f"新规则 v{s.version} 已通过，仅影响之后的匹配。",
        f"Rule v{s.version} adopted for future matches only.",
    )
