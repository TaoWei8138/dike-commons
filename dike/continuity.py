"""Twelve-month aid plans with restricted sponsors, replacement donors and funded floors.

Each unit buys one delivered food parcel, procurement and delivery included. In-kind goods
expire at month end. A confirmed plan is distinct from a cash-backed commitment.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, replace
from random import Random
from statistics import mean
from functools import lru_cache

from .policy import ContinuityPolicy
from .renewal import MONTHS, RenewalBook


@dataclass(frozen=True)
class Grant:
    household: str
    file: str
    units: int
    until: int
    urgent: bool
    kind: str


@dataclass(frozen=True)
class Sponsor:
    name: str
    household: str
    paid: bool


@dataclass(frozen=True)
class Inflow:
    month: int
    public_pledge: int
    public_paid: int
    one_time: int
    gifts: int
    donors: tuple[Sponsor, ...]
    standby: tuple[str, ...]
    project: int = 0


@dataclass(frozen=True)
class Strategy:
    order: str
    horizon: int = 0
    reserve_pct: int = 0
    entry_pct: int = 0
    fast: bool = True
    handoff: bool = False
    review: bool = False
    finish_first: bool = False
    project_buffer: bool = False
    hold_place: int = 0


def strategies(rule: ContinuityPolicy):
    floor = Strategy(
        "floor",
        entry_pct=rule.urgent_entry_pct,
        finish_first=rule.finish_first,
        hold_place=rule.return_periods if rule.pause_priority == "both" else 0,
    )
    secured = replace(floor, horizon=rule.horizon, reserve_pct=rule.reserve_pct)
    matched = replace(secured, handoff=True)
    chosen = replace(matched, review=True)
    return {
        "reset": Strategy("fresh", fast=False),
        "resume": Strategy("fresh"),
        "incumbent": Strategy("incumbent"),
        "floor": floor,
        "secured": secured,
        "matched": matched,
        "equal": Strategy("fresh", handoff=True, review=True),
        "chosen": chosen,
        "finish": replace(chosen, finish_first=True),
        "long": replace(chosen, horizon=2, reserve_pct=60),
        "advance": replace(chosen, project_buffer=True),
    }


def funding(book: RenewalBook, seed: int, shock: bool) -> list[Inflow]:
    """Standing donations are conditional on an active plan. No donor can be charged twice."""
    first = {}
    for e in book.events:
        first.setdefault(e.household, e)
    targets = [e for e in first.values() if e.consent_months >= 2][:8]
    rng = Random(f"sponsors1/{seed}")
    # These schedules generate the environment. Dispatch sees only this month's Inflow.
    stop = {e.household: e.month + rng.randint(2, 6) if rng.random() < 0.70 else MONTHS + 1 for e in targets}
    inflows = []
    for t in range(1, MONTHS + 1):
        rng = Random(f"funding1/{seed}/{t}")
        interruption = shock and t in (6, 7)
        donors = []
        for i, e in enumerate(targets):
            if e.month <= t < e.month + 8:
                ok = rng.random() > 0.08 and t < stop[e.household] and not interruption
                donors.append(Sponsor(f"D{i+1:02}", e.household, ok))
        # New donors agree in advance to one parcel monthly for up to two months.
        standby = tuple(f"B{t:02}-{i+1}" for i in range(rng.choice((0, 0, 1, 1, 1, 2))))
        public = sum(rng.random() < 0.89 for _ in range(4))
        inflows.append(
            Inflow(
                t,
                4,
                0 if interruption else public,
                rng.randrange(1, 5) - 1,
                rng.randrange(3),
                tuple(donors),
                standby,
                1,
            )
        )
    return inflows


def prepaid(flows: list[Inflow]) -> list[Inflow]:
    """An explicit alternative donor contract. Only the fixed project grant moves earlier."""
    if not flows or any(f.project != 1 for f in flows):
        raise ValueError("The study requires the consenting project's fixed monthly installments")
    return [replace(f, project=len(flows) if i == 0 else 0) for i, f in enumerate(flows)]


@dataclass(frozen=True)
class Record:
    """An independent later contact. No simulated need or future balance is exposed."""

    contacted: bool
    visit: int | None
    other: int | None


def reconsider(book: RenewalBook, seed: int) -> dict[str, Record]:
    """Generate independent potential findings. They can be missing or wrong."""
    observations = {}
    for e in book.events:
        rng = Random(f"recheck1/{seed}/{e.id}")

        def read():
            x = rng.random()
            if x < 0.08:
                return None
            if x < 0.19:
                return rng.choice([k for k in range(e.requested + 1) if k != e.need] or [None])
            return e.need

        observations[e.id] = Record(rng.random() < 0.85, read(), read())
    return observations


def plan_months(book: RenewalBook, rule: ContinuityPolicy, seed: int, mode: Strategy, observations: dict):
    """No future events enter a monthly decision. Only a new signed notice supersedes a plan."""
    plans = {}
    schedule = []
    last_end = {}
    for t in range(1, MONTHS + 1):
        statuses = {}
        followups = []
        notices = {e.household: e for e in book.events if e.month == t}
        for h, e in notices.items():
            decision = book.accepted[e.id]
            last = last_end.get(h)
            units = decision.units
            available = t
            if e.requested == 0:
                statuses[h] = "withdrawn"
                if last is not None:
                    last_end[h] = min(last, t - 1)
            elif units and last is not None and t > last + 1:
                fast = mode.fast and 0 < t - last - 1 <= rule.return_periods
                statuses[h] = "return" if fast else "restart"
                # Same potential processing delay under both rules, with one month's lost time if late.
                if Random(f"readmit/{seed}/{e.id}").random() > (0.94 if fast else 0.5):
                    available += 1
                    statuses[h] += "_delayed"
            else:
                statuses[h] = decision.kind
            if units:
                last_end[h] = t + decision.months - 1
            plans[h] = (
                e,
                Grant(h, e.id, units, t + decision.months - 1, decision.urgent, decision.kind),
                available,
            )
        active = {}
        for h, (e, g, available) in plans.items():
            if t >= e.month + e.consent_months:
                continue
            if (
                t == e.month + 1
                and mode.review
                and e.requested
                and not e.unreachable
                and (g.kind in ("bridge", "pause", "check") or g.units < e.requested)
            ):
                # Review, never auto-extend a lapsed consent. Two corroborating new observations
                # can restore a single missing floor through this month only, without taking aid away.
                note = observations[e.id]
                reinstate = (
                    g.until < t
                    and note.contacted
                    and note.visit is not None
                    and note.visit == note.other
                    and note.visit > 0
                )
                followups.append(dict(household=h, prior=e.id, **asdict(note), reinstated=reinstate))
                if reinstate:
                    active[h] = Grant(h, e.id, 1, t, False, "recheck")
                    last_end[h] = t
                    statuses[h] = "recheck"
            if available <= t <= g.until and g.units:
                active[h] = replace(g, urgent=g.urgent and t == e.month)
        schedule.append((active, statuses, followups))
    return schedule


class Sponsors:
    """Named transfers are debited only against that person's approved unit."""

    def __init__(self):
        self.matches: dict[str, tuple[str, int]] = {}
        self.uncovered: dict[str, int] = {}

    def settle(self, flow: Inflow, active: dict[str, Grant], handoff: bool, draw: dict):
        t = flow.month
        live = [d for d in flow.donors if d.household in active]
        if len({d.household for d in live}) != len(live):
            raise ValueError("Only one current sponsorship per household in this trial")
        preferred = {d.household: d.name for d in live if d.paid}
        missed = {d.household: d.name for d in live if not d.paid}
        # A returning sponsor cancels a provisional replacement before debit.
        self.matches = {h: ref for h, ref in self.matches.items() if h in missed and t <= ref[1]}
        if handoff:
            queue = sorted(
                missed.keys() - self.matches.keys(),
                key=lambda h: (not active[h].urgent, -self.uncovered.get(h, 0), draw[h]),
            )
            for h, donor in zip(queue, flow.standby):
                self.matches[h] = (donor, t + 1)
        backup = {h: d for h, (d, _) in self.matches.items()}
        self.uncovered = {h: self.uncovered.get(h, 0) + 1 for h in missed.keys() - backup.keys()}
        payments = preferred | backup
        if len(set(payments.values())) != len(payments) or len(payments) != len(preferred) + len(backup):
            raise ArithmeticError("A replacement donation was double-counted")
        return dict(paid=preferred, missed=missed, replacements=backup)


@lru_cache(maxsize=32768)
def position(seed: int, t: int, h: str) -> float:
    return Random(f"{seed}/{t}/{h}").random()


def restore_place(holds: dict, previous: set, statuses: dict, active: dict, month: int, window: int) -> set:
    """Retain a previous recipient's tie break once, never funds or authority to deliver."""
    if not window:
        return set()
    for h in list(holds):
        if holds[h] < month:
            del holds[h]
    for h in previous:
        if statuses.get(h) == "withdrawn":
            holds[h] = month + window
    returning = holds.keys() & active.keys()
    for h in returning:
        del holds[h]
    return returning


def first_order(active, given, served, continuing, wait, draw, capacity, entry_pct):
    """Share the first-unit rule between monthly replays and incremental receipts."""
    urgent_new = [h for h, g in active.items() if g.urgent and h not in served and not given[h]]
    slots = (capacity * entry_pct + 99) // 100
    entry = sorted(urgent_new, key=lambda h: (-wait.get(h, 0), draw[h]))[:slots]
    order = sorted(
        active, key=lambda h: (-wait.get(h, 0), h not in continuing, not active[h].urgent, draw[h])
    )
    return entry, order


def dispatch(schedule, flows: list[Inflow], strategy: Strategy, lottery: int) -> list[dict]:
    """All terms are integral food parcels. Only public cash can back future installments."""
    if len(schedule) != len(flows):
        raise ValueError("Plans and donations must cover the same calendar")
    sponsor = Sponsors()
    cash = 0
    project = 0
    wait = {}
    served = set()
    previous = set()
    holds = {}
    promised: set[tuple[str, int]] = set()
    ledger = []
    for t, (packet, flow) in enumerate(zip(schedule, flows, strict=True), 1):
        active, statuses, followups = packet
        if (
            flow.month != t
            or not 0 <= flow.public_paid <= flow.public_pledge
            or min(flow.one_time, flow.gifts, flow.project) < 0
        ):
            raise ValueError("Invalid monthly receipts")
        if any(
            h != g.household or g.units <= 0 or g.until < t or statuses.get(h) == "withdrawn"
            for h, g in active.items()
        ):
            raise ValueError("Invalid award")
        retained = restore_place(holds, previous, statuses, active, t, strategy.hold_place)
        continuing = previous | retained
        # Draw for each handle independently so adding a household does not redraw other tie breaks.
        draw = {h: position(lottery, t, h) for h in active}
        opening = cash
        opening_locked = len(promised)
        cash += flow.public_paid + flow.one_time + flow.project
        project_before = project
        project += flow.project
        cancelled = {(h, d) for h, d in promised if statuses.get(h) == "withdrawn"}
        promised -= cancelled
        due = {h for h, d in promised if d == t}
        if not due <= active.keys() or any(d < t for h, d in promised):
            raise ArithmeticError("A cash-backed installment disappeared without withdrawal")
        promised = {(h, d) for h, d in promised if d > t}
        pay = sponsor.settle(flow, active, strategy.handoff, draw)
        restricted = pay["paid"].keys() | pay["replacements"].keys()
        given = {h: int(h in restricted) for h in active}
        capacity = cash - len(promised) - project + flow.gifts
        # A prepaid project grant normally releases one unit monthly. On an observed
        # disruption it may cover an actual first-unit shortfall, never a future pledge.
        released = project
        if strategy.project_buffer and t < len(flows):
            short = max(0, len(active) - len(restricted) - capacity)
            crisis = 2 * flow.public_paid < flow.public_pledge
            released = min(project, max(1, short if crisis else 0))
        project -= released
        capacity += released
        for h in due - restricted:
            given[h] += 1
            capacity -= 1
        if capacity < 0:
            raise ArithmeticError("Insufficient funds for a promised unit")

        def rank(h):
            return (not active[h].urgent, -wait.get(h, 0), draw[h])

        def fill(order, limit=None):
            nonlocal capacity
            for h in order:
                if not capacity:
                    break
                maximum = active[h].units if limit is None else min(limit, active[h].units)
                extra = min(capacity, max(0, maximum - given[h]))
                capacity -= extra
                given[h] += extra

        entry = set()
        new_commitments = []
        if strategy.order == "fresh":
            fill(sorted(active, key=lambda h: (not active[h].urgent, draw[h])))
        elif strategy.order == "incumbent":
            fill(sorted(active, key=lambda h: (h not in previous, rank(h))))
        elif strategy.order == "floor":
            entry, order = first_order(
                active, given, served, continuing, wait, draw, capacity, strategy.entry_pct
            )
            fill(entry, 1)
            fill(order, 1)
            # No unit is put aside before all currently eligible households have a floor.
            # Deposits must be spendable cash, never perishable goods or promised contributions.
            spent_today = sum(given.values()) - len(restricted)
            free = cash - len(promised) - project - max(0, spent_today - flow.gifts)
            quota = min(free, (flow.public_paid + flow.one_time + released) * strategy.reserve_pct // 100)
            if all(given.values()) and strategy.horizon:
                # An interrupted plan without sponsor protection is more exposed.
                candidates = sorted(active, key=lambda h: (h in restricted, rank(h)))
                for offset in range(1, strategy.horizon + 1):
                    future = t + offset
                    for h in candidates:
                        if quota <= 0:
                            break
                        if future > min(active[h].until, len(flows)) or (h, future) in promised:
                            continue
                        if offset > 1 and (h, future - 1) not in promised:
                            continue
                        promised.add((h, future))
                        new_commitments.append((h, future))
                        capacity -= 1
                        quota -= 1
            # Both variants allocate the first unit the same way. The second may prioritize
            # households exactly one parcel away from completion within each top-up pass.
            for unit in range(2, 1 + max((g.units for g in active.values()), default=0)):
                topups = sorted(
                    active, key=lambda h: (strategy.finish_first and active[h].units - given[h] != 1, rank(h))
                )
                fill(topups, unit)
        else:
            raise ValueError("Unknown allocation rule")

        total = sum(given.values())
        general = total - len(restricted)
        used = min(flow.gifts, general)
        cash_spent = general - used
        cash -= cash_spent
        if (
            cash < len(promised) + project
            or any(not 0 <= given[h] <= g.units for h, g in active.items())
            or any(not given[h] for h in due | restricted)
            or cash != opening + flow.public_paid + flow.one_time + flow.project - cash_spent
            or project != project_before + flow.project - released
            or opening_locked + len(new_commitments) != len(cancelled) + len(due) + len(promised)
            or total != used + cash_spent + len(restricted)
        ):
            raise ArithmeticError("Monthly funding or aid ledger failed")
        ledger.append(
            dict(
                month=t,
                opening=opening,
                locked_before=opening_locked,
                public_pledge=flow.public_pledge,
                public_paid=flow.public_paid,
                one_time=flow.one_time,
                project_in=flow.project,
                project_release=released,
                project_locked=project,
                gifts=flow.gifts,
                expired=flow.gifts - used,
                pay=pay,
                due=sorted(due),
                released=sorted(cancelled),
                committed=new_commitments,
                locked_after=len(promised),
                backing=sorted(promised),
                cash_spent=cash_spent,
                closing=cash,
                free=cash - len(promised) - project,
                given=given,
                entry=sorted(entry),
                retained=sorted(retained),
                statuses=statuses,
                followups=followups,
                plans={h: asdict(g) for h, g in active.items()},
            )
        )
        previous = {h for h, q in given.items() if q}
        served |= previous
        wait = {h: wait.get(h, 0) + 1 for h, q in given.items() if not q}
    if promised or project:
        raise ArithmeticError("Outstanding promise beyond study horizon")
    return ledger


def score(book: RenewalBook, ledger: list[dict], outage: tuple[int, ...] = (6, 7)) -> dict:
    """Unblind only after dispatch. Keep cohort denominators fixed across all policies."""
    n = Counter(
        dict.fromkeys(
            (
                "need_months",
                "need_units",
                "paid_months",
                "fully_met",
                "larger_need",
                "larger_help",
                "eligible_pairs",
                "kept_pairs",
                "interruptions",
                "never_served",
                "urgent_new",
                "new_on_time",
                "urgent",
                "urgent_reached",
                "useful",
                "excess",
                "shipped",
                "review_gap",
                "fund_gap",
                "unserved",
                "restored",
                "restored_on_time",
                "after_pause",
                "after_pause_served",
                "donor_missing",
                "handoffs",
                "unmatched",
                "direct",
                "cash_in",
                "gifts",
                "expired",
                "purchased",
                "issued",
                "honored",
                "withdrawn",
                "rechecks",
                "reopened",
                "crisis_need",
                "crisis_served",
                "last_month_cash",
                "max_gap",
            ),
            0,
        )
    )
    prior_need = set()
    prior_received = set()
    paused = set()
    seen = set()
    ever = set()
    gaps = Counter()
    for t, row in enumerate(ledger, 1):
        current = {e.household: e for e in book.events if e.month <= t < e.month + e.consent_months}
        need = {h for h, e in current.items() if e.need > 0}
        got = {h for h, x in row["given"].items() if x > 0} & need
        urgent = {h for h in need if current[h].month == t and current[h].urgent}
        arrivals = urgent - seen
        returning = (need - prior_need) & seen
        resuming = {h for h in paused if h in current and current[h].month == t and current[h].requested}
        n["after_pause"] += len(resuming & need)
        n["after_pause_served"] += len(resuming & got)
        paused -= resuming
        paused.update(h for h, status in row["statuses"].items() if status == "withdrawn")
        n["need_months"] += len(need)
        n["paid_months"] += len(got)
        n["fully_met"] += sum(row["given"][h] >= current[h].need for h in got)
        n["larger_need"] += sum(e.need for e in current.values() if e.need >= 3)
        n["larger_help"] += sum(min(current[h].need, row["given"][h]) for h in got if current[h].need >= 3)
        n["eligible_pairs"] += len(need & prior_need)
        n["kept_pairs"] += len(got & prior_received)
        n["interruptions"] += len((prior_received & need) - got)
        n["urgent"] += len(urgent)
        n["urgent_reached"] += len(urgent & got)
        n["urgent_new"] += len(arrivals)
        n["new_on_time"] += len(arrivals & got)
        n["restored"] += len(returning)
        n["restored_on_time"] += len(returning & got)
        n["review_gap"] += len(need - row["plans"].keys())
        n["fund_gap"] += len((need & row["plans"].keys()) - got)
        n["unserved"] += len(need - got)
        if t in outage:
            n["crisis_need"] += len(need)
            n["crisis_served"] += len(got)
        gaps = Counter({h: gaps[h] + 1 for h in need - got})
        n["max_gap"] = max(n["max_gap"], max(gaps.values(), default=0))
        seen |= need
        ever |= got
        prior_need, prior_received = need, got
        n["need_units"] += sum(e.need for e in current.values())
        n["useful"] += sum(min(current[h].need, row["given"][h]) for h in got)
        n["shipped"] += sum(row["given"].values())
        n["direct"] += len(row["pay"]["paid"])
        n["donor_missing"] += len(row["pay"]["missed"])
        n["handoffs"] += len(row["pay"]["replacements"])
        n["cash_in"] += row["public_paid"] + row["one_time"] + row["project_in"]
        n["gifts"] += row["gifts"]
        n["expired"] += row["expired"]
        n["purchased"] += row["cash_spent"]
        n["issued"] += len(row["committed"])
        n["honored"] += len(row["due"])
        n["withdrawn"] += len(row["released"])
        n["rechecks"] += len(row["followups"])
        n["reopened"] += sum(f["reinstated"] for f in row["followups"])
    n["last_month_cash"] = ledger[-1]["closing"]
    n["never_served"] = len(seen - ever)
    n["unmatched"] = n["donor_missing"] - n["handoffs"]
    n["excess"] = n["shipped"] - n["useful"]
    if (
        n["issued"] != n["honored"] + n["withdrawn"]
        or n["need_months"] != n["paid_months"] + n["review_gap"] + n["fund_gap"]
        or n["shipped"] + n["expired"] + n["last_month_cash"]
        != n["cash_in"] + n["direct"] + n["handoffs"] + n["gifts"]
    ):
        raise ArithmeticError("Cannot reconcile commitments, need or resources")
    return dict(n)


def summarize(rows):
    """Mean outcomes per simulated twelve-month path."""
    return {k: round(mean(r[k] for r in rows), 3) for k in rows[0] if k not in ("seed", "mode", "shock")}


def paired(book: RenewalBook, rule: ContinuityPolicy, seed: int, trials: int):
    if not 1 <= trials <= 250 or not 0 <= seed <= 2**31 - 1 or book.packet():
        raise ValueError("Finish all monthly reviews. Choose 1–250 trials and a 31-bit seed.")
    modes = strategies(rule)
    rows = []
    examples = {}
    for i in range(trials):
        key = seed + i
        records = reconsider(book, key)
        schedules = {
            (s.fast, s.review): plan_months(book, rule, key, s, records)
            for s in (modes["reset"], modes["resume"], modes["chosen"])
        }
        for shock in (False, True):
            inflows = funding(book, key, shock)
            control = None
            for mode, s in modes.items():
                plan = schedules[s.fast, s.review]
                ledger = dispatch(plan, prepaid(inflows) if s.project_buffer else inflows, s, key)
                stats = score(book, ledger)
                if s.review and s.handoff:
                    payments = [r["pay"] for r in ledger]
                    if control is not None and control != payments:
                        raise ArithmeticError("Matched donation streams differ")
                    control = payments
                if i == 0:
                    examples.setdefault("gap" if shock else "regular", {})[mode] = ledger
                rows.append(dict(seed=key, mode=mode, shock=shock, **stats))
    averages = {}
    for shock in (False, True):
        averages["gap" if shock else "regular"] = {
            mode: summarize([r for r in rows if r["mode"] == mode and r["shock"] == shock]) for mode in modes
        }
    files = [dict(**asdict(e), review=book.accepted[e.id].model_dump(mode="json")) for e in book.events]
    return dict(
        seed=seed,
        trials=trials,
        months=MONTHS,
        scenario=book.state["scenario"],
        sources=sorted(set(r["source"] for r in book.state["rounds"])),
        policy=rule.model_dump(),
        strategies={k: asdict(v) for k, v in modes.items()},
        files=files,
        means=averages,
        examples=examples,
    ), rows


SCREEN = (
    "kept_pairs",
    "fully_met",
    "larger_help",
    "useful",
    "new_on_time",
    "crisis_served",
    "unserved",
    "issued",
)


def screen(book: RenewalBook, rule: ContinuityPolicy, seed: int, trials: int):
    """Investigate candidate amendments under a common shock, on disjoint fitting and test streams."""
    if book.packet() or trials < 1 or trials > 250:
        raise ValueError("Invalid candidate comparison")
    base = strategies(rule)["chosen"]
    options = {"current": base}
    for horizon, pct in ((0, 0), (1, 25), (1, 50), (2, 50), (2, 75)):
        for entry in (25, 50, 100):
            for finish in (False, True):
                item = replace(base, horizon=horizon, reserve_pct=pct, entry_pct=entry, finish_first=finish)
                if item not in options.values():
                    options[f"C{len(options):02}"] = item
    options.update(
        {"P" + str(i).zfill(2): replace(v, project_buffer=True) for i, v in enumerate(list(options.values()))}
    )

    def compare(first):
        rows = []
        for i in range(trials):
            key = first + i
            records = reconsider(book, key)
            schedule = plan_months(book, rule, key, base, records)
            stream = funding(book, key, shock=True)
            advance = prepaid(stream)
            reference = None
            for label, variant in options.items():
                ledger = dispatch(schedule, advance if variant.project_buffer else stream, variant, key)
                stats = score(book, ledger)
                funding_signature = (stats["cash_in"], stats["gifts"], [x["pay"] for x in ledger])
                if reference is not None and reference != funding_signature:
                    raise ArithmeticError("Unequal annual funding in candidate screen")
                reference = funding_signature
                rows.append(dict(mode=label, seed=key, **{k: stats[k] for k in SCREEN}))
        return {label: summarize([r for r in rows if r["mode"] == label]) for label in options}, rows

    fit, train = compare(seed)
    required = ("kept_pairs", "new_on_time", "larger_help")
    admissible = [
        k
        for k, r in fit.items()
        if all(r[name] >= fit["current"][name] for name in required)
        and r["useful"] >= 0.99 * fit["current"]["useful"]
    ]
    nominee = max(admissible, key=lambda k: (fit[k]["fully_met"], fit[k]["kept_pairs"], fit[k]["useful"]))
    # Commitments have option value for a family. Also screen for an amendment that
    # preserves at least the current number of individually backed first installments.
    protected = [k for k in admissible if fit[k]["issued"] >= fit["current"]["issued"]]
    personal = max(protected, key=lambda k: (fit[k]["fully_met"], fit[k]["kept_pairs"], fit[k]["useful"]))
    # The candidate is locked before opening the independent donation stream.
    test_seed = seed + 10000
    test, holdout = compare(test_seed)
    constraints = all(test[nominee][name] >= test["current"][name] for name in required) and (
        test[nominee]["useful"] >= 0.99 * test["current"]["useful"]
    )
    return dict(
        options={k: asdict(v) for k, v in options.items()},
        nominee=nominee,
        personal=personal,
        personal_guard=all(test[personal][k] >= test["current"][k] for k in (*required, "issued"))
        and test[personal]["useful"] >= 0.99 * test["current"]["useful"],
        fit=fit,
        test=test,
        eligible=admissible,
        guard_met=constraints,
        fit_seed=seed,
        test_seed=test_seed,
    ), train + holdout


def distribution(book: RenewalBook, rule: ContinuityPolicy, screened: dict, trials: int):
    """Who gains or loses a first parcel? Count both directions on held-out, paired paths."""
    current = Strategy(**screened["options"]["current"])
    candidates = {
        k: Strategy(**screened["options"][k]) for k in ("P00", screened["nominee"], screened["personal"])
    }
    target = {
        t: {e.household: e for e in book.events if e.month <= t < e.month + e.consent_months}
        for t in range(1, MONTHS + 1)
    }
    changes = {k: [Counter() for _ in range(MONTHS)] for k in candidates}
    for i in range(trials):
        seed = screened["test_seed"] + i
        stream = funding(book, seed, True)
        plan = plan_months(book, rule, seed, current, reconsider(book, seed))
        original = dispatch(plan, stream, current, seed)
        for label, variant in candidates.items():
            result = dispatch(plan, prepaid(stream) if variant.project_buffer else stream, variant, seed)
            for t, (a, b) in enumerate(zip(original, result, strict=True), 1):
                row = changes[label][t - 1]
                for h, e in target[t].items():
                    if not e.need:
                        continue
                    before = min(a["given"].get(h, 0), e.need)
                    after = min(b["given"].get(h, 0), e.need)
                    row["gained"] += int(not before and after > 0)
                    row["lost"] += int(before > 0 and not after)
                    row["net_units"] += after - before
                    row["better"] += int(after > before)
                    row["worse"] += int(after < before)
    return {
        label: [
            {k: round(row[k] / trials, 3) for k in ("gained", "lost", "net_units", "better", "worse")}
            for row in months
        ]
        for label, months in changes.items()
    }


def top_up(
    base: list[dict],
    suggestion: list[dict] | None,
    deposit: int,
    lottery: int = 0,
    rule: ContinuityPolicy = ContinuityPolicy(),
) -> tuple[list[dict], int, int]:
    """Fund improvements alongside the live baseline from a separate, already paid project account.

    The two paths are counterfactuals. Only baseline receipts are real. Never add together the
    donations from two paths. The option does not promise any unfunded future supplement.

    Without a proposal, keep the fund for missing first units only. Cover urgent cases or a
    break after last month's delivery. Below the council's monthly collection threshold
    also admit any other uncovered household. No forecast or donor advance is needed.
    """
    if type(deposit) is not int or deposit < 0:
        raise ValueError("Use a nonnegative number of deposited parcels")
    remaining = deposit
    wanted = 0
    ledger = []
    previous = set()
    holds = {}
    for old, other in zip(base, suggestion if suggestion is not None else base, strict=True):
        if old["month"] != other["month"] or old["plans"] != other["plans"] or old["pay"] != other["pay"]:
            raise ValueError("The rider requires identical eligibility and directed donations")
        given = old["given"].copy()
        window = rule.return_periods if suggestion is None and rule.pause_priority != "none" else 0
        retained = restore_place(holds, previous, old["statuses"], old["plans"], old["month"], window)
        continuing = previous | retained
        if suggestion is not None:
            offers = {h: max(0, other["given"][h] - q) for h, q in given.items()}
        else:
            disruption = 100 * old["public_paid"] < rule.reserve_open_pct * old["public_pledge"]
            offers = {
                h: int(
                    not q
                    and (
                        old["plans"][h]["urgent"]
                        or h in continuing
                        or disruption
                        or old["plans"][h]["kind"] == "reconnect"
                    )
                )
                for h, q in given.items()
            }
        wanted += sum(offers.values())
        extra = Counter()
        opening = remaining
        # Baseline tie breaks are already available. All first units precede additional units.
        order = {h: position(lottery, old["month"], h) for h in old["given"]}

        def priority(h):
            # Contact may authorize one late, reserve-only parcel after ordinary first units.
            # It never reopens the regular allocation or a donor's payment authorization.
            if old["plans"][h]["kind"] == "reconnect":
                return 1, order[h]
            ordinary, new = not old["plans"][h]["urgent"], h not in continuing
            if suggestion is None and rule.reserve_priority == "lottery":
                return given[h], order[h]
            if suggestion is None and rule.reserve_priority == "continuity":
                return given[h], new, ordinary, order[h]
            return given[h], ordinary, new, order[h]

        while remaining and any(offers.values()):
            h = min((h for h in offers if offers[h]), key=priority)
            offers[h] -= 1
            given[h] += 1
            extra[h] += 1
            remaining -= 1
        if any(not q <= given[h] <= old["plans"][h]["units"] for h, q in old["given"].items()):
            raise ArithmeticError("A protected award changed")
        # Consolidate the two cash accounts for the existing ledger checks. The extra balance is
        # always segregated and cannot silently back a baseline commitment.
        first = deposit if not ledger else 0
        row = dict(
            old,
            given=given,
            rider=dict(
                opening=opening - first,
                incoming=first,
                extra=dict(extra),
                retained=sorted(retained),
                spent=sum(extra.values()),
                remaining=remaining,
            ),
            opening=old["opening"] + opening - first,
            one_time=old["one_time"] + first,
            closing=old["closing"] + remaining,
            cash_spent=old["cash_spent"] + sum(extra.values()),
        )
        if sum(extra.values()) + remaining != opening:
            raise ArithmeticError("Unbalanced supplementary fund")
        ledger.append(row)
        previous = {h for h, q in given.items() if q}
    return ledger, wanted, remaining


def changes(baseline: list[dict], ledger: list[dict]) -> dict:
    reductions = increases = 0
    for old, new in zip(baseline, ledger, strict=True):
        if old["plans"] != new["plans"] or old["pay"] != new["pay"]:
            raise ArithmeticError("Outcomes require the same approved plans and named donations")
        for h, q in old["given"].items():
            reductions += q > new["given"][h]
            increases += q < new["given"][h]
    return dict(
        reductions=reductions,
        increases=increases,
        rider_balance=ledger[-1].get("rider", {}).get("remaining", 0),
    )


def validate_transfer(book: RenewalBook, rule: ContinuityPolicy, screened: dict, seed: int, trials: int):
    """Freeze the nominations before applying them to another cohort. No repeat fitting."""
    if book.packet() or not 1 <= trials <= 250:
        raise ValueError("Use a complete second cohort")
    labels = dict.fromkeys(("current", screened["nominee"], screened["personal"]))
    fixed = {k: Strategy(**screened["options"][k]) for k in labels}
    deposits = (0, 3, 6, 12)
    modes = [*fixed, *[f"extra{x}" for x in deposits], "all_extra", "free6", "first3", "first6", "first12"]
    rows = []
    example = {}
    for i in range(trials):
        key = seed + i
        schedule = plan_months(book, rule, key, fixed["current"], reconsider(book, key))
        for shock in (False, True):
            stream = funding(book, key, shock)
            paths = {
                k: dispatch(schedule, prepaid(stream) if v.project_buffer else stream, v, key)
                for k, v in fixed.items()
            }
            current = paths["current"]
            proposal = paths[screened["personal"]]
            for x in deposits:
                merged, cost, _ = top_up(current, proposal, x, key)
                paths[f"extra{x}"] = merged
            # Diagnostic only. This ceiling is visible only after the year closes.
            paths["all_extra"] = top_up(current, proposal, cost, key)[0]
            # Equal-resources control: spend the same six new units as unrestricted cash.
            unrestricted = [replace(stream[0], one_time=stream[0].one_time + 6), *stream[1:]]
            paths["free6"] = dispatch(schedule, unrestricted, fixed["current"], key)
            for x in deposits[1:]:
                paths[f"first{x}"] = top_up(current, None, x, key, rule)[0]
            if i == 0:
                example["gap" if shock else "regular"] = {
                    k: items for k, items in paths.items() if k != "all_extra"
                }
            for k, ledger in paths.items():
                results = score(book, ledger)
                rows.append(
                    dict(
                        seed=key,
                        mode=k,
                        shock=shock,
                        additional_needed=cost,
                        **changes(current, ledger),
                        **results,
                    )
                )
    summary = {}
    for shock in (False, True):
        group = [r for r in rows if r["shock"] == shock]
        costs = sorted(r["additional_needed"] for r in group if r["mode"] == "current")
        metrics = {m: summarize([r for r in group if r["mode"] == m]) for m in modes}
        old = metrics["current"]
        alt = metrics[screened["personal"]]
        failed = [k for k in ("kept_pairs", "new_on_time", "larger_help", "issued") if alt[k] < old[k]]
        if alt["useful"] < 0.99 * old["useful"]:
            failed.append("useful")
        summary["gap" if shock else "regular"] = dict(
            metrics=metrics,
            failures=failed,
            costs=dict(
                min=min(costs), mean=mean(costs), p90=costs[(9 * len(costs) + 9) // 10 - 1], max=max(costs)
            ),
        )
    return dict(
        seed=seed,
        scenario=book.state["scenario"],
        sample=example,
        comparison=summary,
        sources=sorted({x["source"] for x in book.state["rounds"]}),
        files=[dict(**asdict(e), review=book.accepted[e.id].model_dump(mode="json")) for e in book.events],
    ), rows


def outages(book: RenewalBook, rule: ContinuityPolicy, seed: int, trials: int):
    """Slide a two-month interruption across another cohort without tuning on the results.

    Even the project donor misses both payments. Do not assume a full-year advance is
    possible. Spot gifts and voluntary replacements remain available on the usual terms.
    """
    if book.packet() or not 1 <= trials <= 250:
        raise ValueError("Use a completed outage cohort")
    strategy = strategies(rule)["chosen"]
    variants = {"first6": rule}
    for priority in ("urgent", "continuity", "lottery"):
        for threshold in (0, 25, 50, 75, 100):
            candidate = rule.model_copy(update={"reserve_priority": priority, "reserve_open_pct": threshold})
            if candidate != rule:
                variants[f"{priority}_{threshold}"] = candidate
    pause_options = {
        f"pause_{p}": rule.model_copy(update={"pause_priority": p}) for p in ("none", "reserve", "both")
    }
    modes = ("current", "free6", *variants, *pause_options)
    rows = []
    examples = {}
    for i in range(trials):
        key = seed + i
        schedule = plan_months(book, rule, key, strategy, reconsider(book, key))
        normal = funding(book, key, shock=False)
        for start in range(1, MONTHS):
            outage = (start, start + 1)
            stream = [
                replace(f, public_paid=0, project=0, donors=tuple(replace(d, paid=False) for d in f.donors))
                if f.month in outage
                else f
                for f in normal
            ]
            extra = [replace(stream[0], one_time=stream[0].one_time + 6), *stream[1:]]
            baseline = dispatch(schedule, stream, strategy, key)
            paths = dict(
                current=baseline,
                free6=dispatch(schedule, extra, strategy, key),
                **{
                    name: top_up(baseline, None, 6, key, candidate)[0] for name, candidate in variants.items()
                },
            )
            # Keep the same filing delay, grant decisions, external receipts and six-unit deposit.
            # Only the ranking of a previously served voluntary returnee is varied here.
            for name, candidate in pause_options.items():
                alt = strategies(candidate)["chosen"]
                live = baseline if alt == strategy else dispatch(schedule, stream, alt, key)
                paths[name] = top_up(live, None, 6, key, candidate)[0]
            if i == 0 and start == 6:
                examples = {k: paths[k] for k in ("current", "free6", "first6", *pause_options)}
            for name, ledger in paths.items():
                rows.append(
                    dict(
                        seed=key,
                        mode=name,
                        start=start,
                        displaced_vs_first6=changes(paths["first6"], ledger)["reductions"],
                        **changes(baseline, ledger),
                        **score(book, ledger, outage),
                    )
                )

    def aggregate(group):
        return {
            name: summarize(
                [{k: v for k, v in row.items() if k != "start"} for row in group if row["mode"] == name]
            )
            for name in modes
        }

    return dict(
        seed=seed,
        scenario=book.state["scenario"],
        sources=sorted({x["source"] for x in book.state["rounds"]}),
        files=[dict(**asdict(e), review=book.accepted[e.id].model_dump(mode="json")) for e in book.events],
        sample=examples,
        options={
            k: dict(reserve_priority=v.reserve_priority, reserve_open_pct=v.reserve_open_pct)
            for k, v in variants.items()
        },
        means=aggregate(rows),
        by_start=[aggregate([r for r in rows if r["start"] == t]) for t in range(1, MONTHS)],
    ), rows
