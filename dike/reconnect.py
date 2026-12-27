"""Can a new, independent same-month visit recover a missed first parcel?"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from random import Random

from .continuity import (
    Grant,
    dispatch,
    funding,
    plan_months,
    reconsider,
    score,
    strategies,
    summarize,
    top_up,
)
from .policy import ContinuityPolicy
from .renewal import RenewalBook

VARIANTS = ("closed", "visit", "low_contact", "shared_error")


@dataclass(frozen=True)
class Visit:
    contacted: bool
    signed: bool
    local: int | None
    independent: int | None

    def confirmed(self):
        return (
            self.contacted
            and self.signed
            and self.local is not None
            and self.local == self.independent
            and self.local > 0
        )


def contacts(book: RenewalBook, seed: int, mode: str) -> dict[str, Visit]:
    """Generate observations only. Wrong evidence can agree even when there is no need."""
    if mode not in VARIANTS:
        raise ValueError("Unknown visit scenario")
    result = {}
    for e in book.events:
        if mode == "closed" or not e.requested or book.accepted[e.id].units:
            continue
        rng = Random(f"contact1/{seed}/{e.id}")
        chance = 0.6 if e.unreachable else 0.85
        contacted = rng.random() < (0.5 * chance if mode == "low_contact" else chance)
        signed = contacted and rng.random() < 0.90

        def reading():
            value = rng.random()
            if value < 0.10:
                return None
            if value < 0.20:
                return rng.choice([q for q in range(e.requested + 1) if q != e.need])
            return e.need

        local, second = reading(), reading()
        if mode == "shared_error" and rng.random() < 0.5:
            second = local
        result[e.id] = Visit(contacted, signed, local if signed else None, second if signed else None)
    return result


def reconnect(book: RenewalBook, ledger: list[dict], visits: dict[str, Visit]) -> list[dict]:
    """An opt-in opening for the separate fund. Never restore a withdrawn plan."""
    pending = {e.id: e for e in book.events if e.requested and book.accepted[e.id].units == 0}
    if visits.keys() - pending.keys():
        raise ValueError("Do not contact a withdrawn or already funded case")
    result = [dict(row, given=row["given"].copy(), plans=row["plans"].copy()) for row in ledger]
    for key, note in visits.items():
        e = pending[key]
        row = result[e.month - 1]
        if (
            row["month"] != e.month
            or row["statuses"].get(e.household) not in ("pause", "check")
            or e.household in row["plans"]
        ):
            raise ValueError("Contact does not match a current closed file")
        if note.confirmed() and note.local <= e.requested:
            row["plans"][e.household] = asdict(Grant(e.household, e.id, 1, e.month, False, "reconnect"))
            row["given"][e.household] = 0
    return result


def compare_visits(books: list[RenewalBook], rule: ContinuityPolicy, seed: int, trials: int):
    """Same decisions and receipts, including six deposited units. Count visits separately."""
    if not books or any(b.packet() for b in books) or not 1 <= trials <= 250:
        raise ValueError("Use completed books")
    strategy = strategies(rule)["chosen"]
    rows = []
    for i in range(trials):
        stats = {mode: Counter() for mode in VARIANTS}
        for j, book in enumerate(books):
            key = seed + i + j * 1000
            schedule = plan_months(book, rule, key, strategy, reconsider(book, key))
            baseline = dispatch(schedule, funding(book, key, True), strategy, key)
            control = top_up(baseline, None, 6, key, rule)[0]
            pending = [e for e in book.events if e.requested and not book.accepted[e.id].units]
            for name in VARIANTS:
                visits = contacts(book, key, name)
                live = top_up(reconnect(book, baseline, visits), None, 6, key, rule)[0]
                r = score(book, live)
                if any(
                    q > after["given"][h]
                    for old, after in zip(baseline, live, strict=True)
                    for h, q in old["given"].items()
                ):
                    raise ArithmeticError("An existing award was lost during outreach")
                served = [e for e in pending if live[e.month - 1]["given"].get(e.household)]
                stats[name].update(
                    dict(
                        attempts=len(visits),
                        consent=sum(x.signed for x in visits.values()),
                        authorized=sum(x.confirmed() for x in visits.values()),
                        missed_need=sum(e.need > 0 for e in pending),
                        restored=sum(e.need > 0 for e in served),
                        unreachable_restored=sum(e.need > 0 and e.unreachable for e in served),
                        wrong=sum(e.need == 0 for e in served),
                        displaced=sum(
                            q > after["given"][h]
                            for old, after in zip(control, live, strict=True)
                            for h, q in old["given"].items()
                        ),
                        useful=r["useful"],
                        kept_pairs=r["kept_pairs"],
                        new_on_time=r["new_on_time"],
                        remainder=live[-1]["rider"]["remaining"],
                    )
                )
        rows.extend(dict(mode=k, seed=seed + i, **values) for k, values in stats.items())
    return dict(
        seed=seed,
        books=len(books),
        means={k: summarize([r for r in rows if r["mode"] == k]) for k in VARIANTS},
    ), rows
