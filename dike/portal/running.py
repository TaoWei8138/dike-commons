"""A private, stateful organization. Arrivals are not derived from the replay cursor."""

import secrets
import time
from random import Random

from ..renewal import Resolution
from . import allocation, intake
from .casefiles import FILES
from .followups import CORRECTION, REVISIONS
from .models import ITEMS, Run, allowed, require
from .rulings import DECISIONS, RECONSIDERED

INTERVALS = (2, 6, 15)
TICKS_PER_MONTH = 16


def cadence(run):
    # Keep unattended sessions moving without generating thousands of files overnight.
    return run.interval if run.cycles < run.accelerated_until else 300


def enter(s, en=False):
    allowed(s.demo and not s.live)
    s.live = Run(en=en, running=True)
    s.live.next_tick = time.time() + cadence(s.live)
    s.members.update({"sim:helper": "helper", "sim:witness": "witness", "sim:donor": "donor"})
    for spec in ("C01", "C02", "C04"):
        file_case(s, spec)


def file_case(s, spec, existing=""):
    run = s.live
    f = (REVISIONS if existing else FILES)[spec]
    locale = int(run.en)
    data = dict(
        units=f.units,
        months=f.months,
        item=f.item,
        statement=f.statement[locale],
        evidence=f.evidence[locale],
        listed=f.listed,
        urgent=f.urgent,
    )
    if existing:
        r = s.requests[existing]
        if not r.owner:
            # This fictitious resident returns in person to correct the register.
            r.version += 1
            r.result = None
            r.reviewer = ""
            for k, v in data.items():
                setattr(r, k, v)
            intake.enqueue(s, r, False)
        else:
            intake.submit(s, r.owner, data, False, existing)
    else:
        run.arrivals += 1
        owner = f"sim:family{run.arrivals}"
        s.members[owner] = "applicant"
        r, code = intake.submit(s, owner if f.route == "self" else "sim:helper", data)
        if code:
            intake.confirm(s, "sim:witness" if f.route == "offline" else owner, code, False, True, f.listed)
        run.actors[r.id] = spec
    run.outstanding[r.id] = spec + ("+" if existing else "")


def arrive(s, rng):
    recent = list(s.live.actors.values())[-6:]
    fresh = set(FILES) - set(s.live.actors.values())
    choices = sorted(fresh or set(FILES) - set(recent))
    file_case(s, rng.choice(choices))


def review_one(s, r):
    run = s.live
    spec = run.outstanding.pop(r.id, "")
    if not spec:
        # A member's original writing is never mapped to a fixture decision.
        intake.practice(s, r, match=False)
    else:
        ruling = (RECONSIDERED if spec.endswith("+") else DECISIONS)[spec.rstrip("+")]
        result = Resolution(
            id="N100",
            kind=ruling.kind,
            units=ruling.units,
            months=ruling.months,
            urgent=ruling.urgent,
            reason=ruling.reason[int(run.en)],
        )
        intake.finish(s, r, result, "chatgpt", match=False)


def review(s):
    pending = [r for r in s.requests.values() if r.state == "queued" and not r.external_review]
    # Finish the whole batch before any applicant competes for existing stock.
    for r in pending:
        review_one(s, r)
    if pending:
        allocation.distribute(s)


def follow_up(s):
    for key, spec in list(s.live.actors.items()):
        r = s.requests[key]
        if r.state == "check" and spec == "C04":
            s.log("finding", case=key, text=CORRECTION[int(s.live.en)])
            intake.stop(s, r.owner, key, True)
        elif (r.state == "check" and spec == "C12") or (
            spec == "C03"
            and r.state == "approved"
            and r.result.kind == "bridge"
            and s.quantity(r) == 1
            and not s.pending(r)
        ):
            file_case(s, spec, key)


def simulate_gift(s, rng):
    gaps = s.shortages()
    options = [k for k, n in gaps.items() if n]
    item = rng.choice(options + ["cash"]) if options else rng.choice(["food", "warm", "care", "cash"])
    amount = rng.randint(1, 3)
    months = rng.choice([1, 1, 1, 2])
    allocation.donate(s, "sim:donor", item, amount, months)


def pulse(s, now=None, rng=None):
    """Advance a single transaction. Only generated households can auto-receive."""
    run = s.live
    allowed(s.demo and run)
    now = time.time() if now is None else now
    rng = rng or Random(secrets.randbits(64))
    run.cycles += 1
    tick = run.cycles
    for key in run.actors:
        r = s.requests[key]
        if s.pending(r):
            allocation.receive(s, r)
    if tick % 4 == 0:
        follow_up(s)
    review(s)
    if tick % TICKS_PER_MONTH == 0:
        allocation.advance_month(s)
    if run.households and tick % 3 == 0:
        arrive(s, rng)
    if run.gifts and tick % 2 == 0:
        simulate_gift(s, rng)
    if run.running:
        run.next_tick = now + cadence(run)


def control(s, form):
    allowed(s.demo and s.live)
    run = s.live
    op = form.get("op")
    if op == "start":
        require(not run.running, status=409)
        run.running = True
        run.accelerated_until = run.cycles + TICKS_PER_MONTH * 6
        pulse(s)
    elif op == "pause":
        run.running = False
    elif op == "once":
        require(not run.running, status=409)
        pulse(s)
    elif op == "arrival":
        arrive(s, Random(secrets.randbits(64)))
    elif op in ("stop-gifts", "resume-gifts"):
        run.gifts = op == "resume-gifts"
        s.log("gift_flow", enabled=run.gifts)
    elif op == "accelerate":
        run.accelerated_until = run.cycles + TICKS_PER_MONTH * 6
        run.next_tick = time.time() + run.interval
    elif op == "review":
        review(s)
    elif op == "settings":
        require(form.get("interval") in {str(i) for i in INTERVALS})
        run.interval = int(form["interval"])
        run.gifts = form.get("gifts") == "yes"
        run.households = form.get("households") == "yes"
        run.accelerated_until = run.cycles + TICKS_PER_MONTH * 6
        run.next_tick = time.time() + run.interval
        s.log("settings", seconds=run.interval, gifts=run.gifts, households=run.households)
    else:
        require(False)


def participant(s, role):
    allowed(s.demo and s.live)
    return next(m for m, v in s.members.items() if v == role and not m.startswith("sim:"))


def context(s):
    run = s.live
    own = participant(s, "applicant")
    records = [r for r in reversed(s.requests.values()) if r.state not in ("ended", "withdrawn", "paused")]
    mine = [r for r in reversed(s.requests.values()) if r.owner == own]
    titles = {key: FILES[spec].title for key, spec in run.actors.items()}
    from .desk import EVENTS

    stock = dict.fromkeys(ITEMS, 0)
    donor = participant(s, "donor")
    last_gift = None
    for d in s.deposits.values():
        g = s.gifts[d.gift]
        if g.member == donor:
            last_gift = d
        if d.unrestricted or not g.target:
            stock[g.item] += d.left
    return dict(
        run=run,
        cadence=cadence(run),
        live_cases=records,
        owned=mine,
        case_names=titles,
        queue_size=sum(r.state == "queued" for r in records),
        local_queue=any(r.state == "queued" and not r.external_review for r in records),
        gaps=s.shortages(),
        stock=stock,
        last_gift=last_gift,
        event_names=EVENTS,
        intervals=INTERVALS,
        month_ticks=TICKS_PER_MONTH,
        recent=[
            e
            for e in reversed(s.journal)
            if e.kind
            in (
                "submitted",
                "decision",
                "allocate",
                "receive",
                "deposit",
                "period",
                "release",
                "reserve",
                "finding",
                "adopted",
                "due",
                "withdrawn",
                "paused",
                "paused_gift",
                "resumed_gift",
                "gift_flow",
                "settings",
                "blocked",
                "interrupted",
            )
        ][:16],
    )
