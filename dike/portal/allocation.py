"""Incremental receipts and fulfillment under the same first-parcel order used in replay."""

from collections import Counter

from ..continuity import Grant, first_order, position
from .models import Delivery, Deposit, Gift, Space, allowed, period_name, require, stamp


def donate(s: Space, who, item, units, months, target=""):
    allowed(s.members.get(who) == "donor")
    if target:
        r = s.requests.get(target)
        require(
            r and r.listed and r.state == "approved" and r.item == item and s.quantity(r) < r.result.units,
            "这笔定向需求已变化，请重新选择。",
            "This listed need changed. Please select again.",
        )
        require(units == 1, "定向支持每期一份。", "Named sponsorship is one parcel per period.")
        require(not s.direct_paid(r), "本期已收到定向支持。", "Already sponsored this period.")
        require(
            not any(g.target == target and g.running and g.until >= s.period for g in s.gifts.values()),
            "本期已有接续人。",
            "A sponsor has already stepped in.",
        )
    g = Gift(
        id=s.identifier("G"),
        member=who,
        item=item,
        units=units,
        start=s.period,
        until=s.period + months - 1,
        target=target,
    )
    s.gifts[g.id] = g
    s.log("plan", gift=g.id, case=target, units=units, months=months)
    deposit(s, g)
    distribute(s)
    return g


def deposit(s, g):
    if not (g.running and g.start <= s.period <= g.until and g.last < s.period):
        return
    if g.target:
        r = s.requests[g.target]
        if not r.listed or r.state != "approved" or r.until < s.period or s.quantity(r) >= r.result.units:
            return
        if s.direct_paid(r):
            return
    d = Deposit(id=s.identifier("D"), gift=g.id, period=s.period, amount=g.units, left=g.units)
    s.deposits[d.id] = d
    s.log("deposit", deposit=d.id, case=g.target, units=d.amount)
    g.last = s.period
    s.notify(
        g.member,
        f"捐赠 {g.id} 本期已到账 {g.units} 个单位。",
        f"Gift {g.id} posted {g.units} units this period.",
    )
    if g.target:
        assign(s, d, s.requests[g.target], 1)


def toggle(s, who, key):
    g = s.gifts.get(key)
    allowed(g and g.member == who)
    require(g.until >= s.period and g.until > g.start)
    if not g.running and g.target:
        require(
            not any(x.target == g.target and x.running and x.until >= s.period for x in s.gifts.values()),
            "已有接续人，原计划不会重复扣款。",
            "A replacement is active. No duplicate charge.",
        )
    g.running = not g.running
    s.log("resumed_gift" if g.running else "paused_gift", gift=g.id, case=g.target)
    if g.running:
        deposit(s, g)
        distribute(s)
    s.notify(
        who,
        "已恢复定期计划。" if g.running else "已暂停定期计划，已到账的捐赠不变。",
        "Recurring gift resumed." if g.running else "Plan paused. Posted gifts remain unchanged.",
    )


def open_to_pool(s, who, key):
    d = s.deposits.get(key)
    allowed(d and s.gifts[d.gift].member == who)
    require(s.gifts[d.gift].target and d.left == d.amount and not d.unrestricted)
    d.unrestricted = True
    s.log("unrestricted", deposit=d.id, case=s.gifts[d.gift].target, units=d.left)
    s.notify(
        who,
        "已将这份退回的物资改作公共捐赠，后续定向计划不变。",
        "This returned unit is now unrestricted. Future installments are unchanged.",
    )
    distribute(s)


def assign(s, d, r, n, due=None, *, queue=0):
    if not 0 < n <= d.left:
        raise ArithmeticError("Insufficient balance")
    d.left -= n
    x = Delivery(
        id=s.identifier("P"),
        case=r.id,
        deposit=d.id,
        period=due or s.period,
        amount=n,
        status="reserved" if due else "ready",
    )
    s.deliveries[x.id] = x
    s.log("reserve" if due else "allocate", delivery=x.id, queue=queue, before=d.left + n)
    if due:
        r.version += 1
        s.event(r, f"{period_name(due)} 的首份已有备款。", f"One parcel is backed for {period_name(due)}.")
    else:
        announce(s, r, x)


def announce(s, r, x):
    r.version += 1
    s.event(r, f"已分配 {x.amount} 份，收到后请确认签收。", f"{x.amount} allocated. Confirm once received.")
    g = s.gifts[s.deposits[x.deposit].gift]
    s.notify(
        g.member,
        f"捐赠 {g.id} 中有 {x.amount} 份已分配，等待签收。",
        f"{x.amount} from gift {g.id} allocated. Awaiting receipt.",
    )


def release(s, r):
    for x in s.deliveries_for(r):
        if x.status == "received":
            continue
        d = s.deposits[x.deposit]
        d.left += x.amount
        x.status = "released"
        s.log("release", delivery=x.id, before=d.left - x.amount)
        g = s.gifts[d.gift]
        s.notify(
            g.member,
            f"捐赠 {g.id} 中 {x.amount} 份未签收额度已释放。",
            f"{x.amount} unreceived units released from {g.id}.",
        )


def receive(s, r):
    awaiting = s.pending(r)
    require(awaiting, "没有待签收的份额。", "No pending delivery.")
    r.version += 1
    for x in awaiting:
        x.status = "received"
        x.received_at = stamp()
        s.log("receive", delivery=x.id, offline=bool(r.witness and not r.owner))
        g = s.gifts[s.deposits[x.deposit].gift]
        s.notify(
            g.member,
            f"捐赠 {g.id} 中 {x.amount} 份已签收。谢谢你的支持。",
            f"{x.amount} from gift {g.id} received. Thank you.",
        )
    s.event(r, "已确认签收。", "Receipt confirmed.")


def distribute(s: Space):
    """Committed deliveries stay fixed. Match item stock before flexible simulated funds."""
    active = {
        r.id: r for r in s.requests.values() if r.state == "approved" and r.start <= s.period <= r.until
    }
    for g in s.gifts.values():
        if g.target and g.target in active:
            deposit(s, g)
    policy = s.policy.continuity
    given = {h: s.quantity(r) for h, r in active.items()}
    served = {x.case for x in s.deliveries.values() if x.status in ("received", "ready")}
    previous = {
        x.case
        for x in s.deliveries.values()
        if x.period == s.period - 1 and x.status in ("received", "ready")
    }
    wait = {h: s.period - r.start for h, r in active.items()}
    draw = {h: position(s.lottery, s.period, h) for h in active}
    grants = {
        h: Grant(h, h, r.result.units, r.until, r.result.urgent and r.start == s.period, "fund")
        for h, r in active.items()
    }

    def candidates(ids, preferred=()):
        return [
            dict(
                case=h,
                age=wait[h],
                continuing=h in previous,
                urgent=grants[h].urgent,
                first_time=h not in served,
                preferred=h in preferred,
                draw=draw[h],
                given=given[h],
                approved=grants[h].units,
                item=active[h].item,
            )
            for h in ids
        ]

    available = [d for d in s.deposits.values() if d.left and (d.unrestricted or not s.gifts[d.gift].target)]
    for d in sorted(available, key=lambda d: s.gifts[d.gift].item == "cash"):
        item = s.gifts[d.gift].item
        matches = {h: g for h, g in grants.items() if item in (active[h].item, "cash") and given[h] < g.units}
        entry, order = first_order(
            matches, given, served, previous, wait, draw, d.left, policy.urgent_entry_pct
        )

        def rank(h):
            return (
                policy.finish_first and matches[h].units - given[h] != 1,
                not matches[h].urgent,
                -wait[h],
                draw[h],
            )

        for limit in (1, 2, 3):
            if not d.left:
                break
            ranked = dict.fromkeys(entry + order) if limit == 1 else sorted(matches, key=rank)
            eligible = [h for h in ranked if given[h] < min(limit, matches[h].units)]
            if not eligible:
                continue
            # Record the very same ordered list that is consumed below, including
            # the people beyond the cutoff. Never reconstruct it from later stock.
            capacity = d.left
            queue = s.log(
                "queue",
                deposit=d.id,
                stage=limit,
                capacity=capacity,
                candidates=candidates(eligible, entry if limit == 1 else ()),
                entry_pct=policy.urgent_entry_pct,
                finish_first=policy.finish_first,
                lottery=s.lottery,
            )
            for h in eligible[:capacity]:
                assign(s, d, active[h], 1, queue=queue)
                given[h] += 1

    # A new commitment uses only unused flexible receipts, after current needs.
    if all(given.values()) and policy.horizon:
        cash = [d for d in s.deposits.values() if s.gifts[d.gift].item == "cash" and d.period == s.period]
        cash_total = sum(d.amount for d in cash)
        quota = cash_total * policy.reserve_pct // 100
        quota -= sum(
            x.amount
            for x in s.deliveries.values()
            if x.status == "reserved" and s.deposits[x.deposit] in cash
        )
        for step in range(1, policy.horizon + 1):
            due = s.period + step
            order = sorted(active, key=lambda h: (not grants[h].urgent, draw[h]))
            eligible = [h for h in order if due <= active[h].until and not s.quantity(active[h], due)]
            capacity = min(quota, sum(d.left for d in cash))
            if not eligible or capacity <= 0:
                continue
            queue = s.log(
                "queue",
                stage=0,
                capacity=capacity,
                candidates=candidates(eligible),
                lottery=s.lottery,
                due=due,
                quota=quota,
                reserve_pct=policy.reserve_pct,
                cash_total=cash_total,
                item="cash",
            )
            for h in eligible[:capacity]:
                d = next(d for d in cash if d.left)
                assign(s, d, active[h], 1, due, queue=queue)
                quota -= 1
    reconcile(s)


def reconcile(s):
    used = Counter()
    for x in s.deliveries.values():
        d = s.deposits[x.deposit]
        g = s.gifts[d.gift]
        r = s.requests[x.case]
        if (
            x.amount < 1
            or g.item not in (r.item, "cash")
            or (g.target and not d.unrestricted and g.target != r.id)
        ):
            raise ArithmeticError("Incompatible delivery")
        if x.status != "released":
            used[d.id] += x.amount
        if x.status == "reserved" and (g.item != "cash" or x.period <= s.period or x.period > r.until):
            raise ArithmeticError("Invalid commitment")
    for d in s.deposits.values():
        if d.left < 0 or d.left + used[d.id] != d.amount:
            raise ArithmeticError("Deposit does not reconcile")


def advance_month(s: Space):
    # A prior shortfall must not disappear when a grant expires or is renewed.
    for r in s.requests.values():
        if r.state == "approved":
            filled = s.quantity(r)
            s.log(
                "close",
                case=r.id,
                approved=r.result.units,
                matched=filled,
                gap=max(0, r.result.units - filled),
            )
    s.period += 1
    s.log("period")
    for r in s.requests.values():
        if r.state == "approved" and r.until < s.period:
            r.state = "ended"
            s.log("ended", case=r.id)
            s.event(
                r, "本期授权结束。如仍有需要，可更新申请。", "Your term ended. Update the request if needed."
            )
    for x in list(s.deliveries.values()):
        if x.status == "reserved" and x.period == s.period:
            r = s.requests[x.case]
            if r.state != "approved":
                raise ArithmeticError("Missing approved plan")
            x.status = "ready"
            s.log("due", delivery=x.id)
            announce(s, r, x)
    for g in s.gifts.values():
        deposit(s, g)
    distribute(s)
