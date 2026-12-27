"""An isolated replayable organization. There are no user accounts or API calls here.

Each step runs the same intake, validation, matching, release and receipt functions
as the member app. Only the fictional arrivals and my adjudications are fixed.
"""

from ..renewal import Resolution
from . import allocation, intake
from .casefiles import FILES
from .followups import CORRECTION, REVISIONS
from .models import Space, ITEMS, require
from .rulings import DECISIONS, RECONSIDERED


STEPS = (
    ("首批申请与核对", "Initial requests and checks"),
    ("再审四户", "Four more decisions"),
    ("渡口家庭获得定向接续", "A ferry worker finds a sponsor"),
    ("两份食品，三户等候", "Two food parcels, three households"),
    ("两套保暖包先到", "Two warm kits arrive"),
    ("补录一人，撤回一笔重复申请", "One correction and a duplicate withdrawn"),
    ("日用品与一笔灵活资金到账", "Essentials and flexible funds arrive"),
    ("签收后定向资助中断", "Receipts and a sponsor pause"),
    ("第二月，兑现上期备款", "Month two, a reserve comes due"),
    ("四份新申请进入", "Four new requests"),
    ("提前迁出，捐赠接力", "Early exit and a replacement sponsor"),
    ("食品短缺，首份如何排序", "Food shortage and first-parcel order"),
    ("误送有了结果，补入一笔资金", "Misdelivery confirmed, funds arrive"),
    ("第二月签收，缺口仍留档", "Month two receipts and shortfalls"),
    ("第三月，一户续助与两户新申请", "Month three, one renewal and two arrivals"),
    ("本人暂停，定向物资保留", "Recipient pauses, restricted stock held"),
    ("捐赠人同意转入公共池", "Donor releases stock to the pool"),
    ("补入日用品，仍有食品缺口", "Essentials arrive, food still needed"),
)
LAST = len(STEPS)
START = 2026 * 12
SHORTAGE = 12


def replay(step=LAST, *, item="", units=0, at=0, share=25, change=1, en=False):
    """Recompute a prefix, optionally adding a single what-if donation after a chosen step."""
    require(1 <= step <= LAST)
    require(share in (0, 25, 50, 75, 100) and 1 <= change <= LAST)
    require((not item and not units and not at) or (item in ITEMS and 1 <= units <= 20 and 1 <= at <= LAST))
    locale = int(en)
    s = Space(
        period=START,
        lottery=33,
        members={
            "relay": "helper",
            "desk": "witness",
            "pool": "donor",
            "first": "donor",
            "second": "donor",
            "whatif": "donor",
        },
    )
    s._fictional_ids = True
    offline = {}
    sponsors = {}

    def review(key, updated=False):
        f = (REVISIONS if updated else FILES)[key]
        applicant = "owner-" + key
        s.members[applicant] = "applicant"
        data = dict(
            item=f.item,
            units=f.units,
            months=f.months,
            urgent=f.urgent,
            statement=f.statement[locale],
            evidence=f.evidence[locale],
            listed=f.listed,
        )
        if updated:
            if key in offline:
                intake.confirm(s, applicant, offline.pop(key), True, True)
            r, _ = intake.submit(s, applicant, data, True, key)
        else:
            who = applicant if f.route == "self" else "relay"
            r, code = intake.submit(s, who, dict(id=key, **data), True)
            if code:
                signer = "desk" if f.route == "offline" else applicant
                r, private = intake.confirm(s, signer, code, True, True, f.listed)
                if private:
                    offline[key] = private
        job = intake.lease(s)
        if not job or job.id != r.id:
            raise ValueError("Exercise cases must be considered in filing order")
        ruling = (RECONSIDERED if updated else DECISIONS)[key]
        reply = Resolution(
            id="N100",
            kind=ruling.kind,
            units=ruling.units,
            months=ruling.months,
            urgent=ruling.urgent,
            reason=ruling.reason[locale],
        )
        intake.resolve(s, job, reply, source="chatgpt")

    def sponsor(name, months):
        r = s.requests["C06"]
        if s.quantity(r) < r.result.units and r.listed and not s.direct_paid(r):
            sponsors[name] = allocation.donate(s, name, "food", 1, months, r.id)
        else:
            s.log("skipped", case=r.id)

    def sign(*keys):
        for k in keys or s.requests:
            r = s.requests[k]
            if s.pending(r):
                allocation.receive(s, r)

    for turn in range(1, step + 1):
        s._step = turn
        if turn == change and share != s.policy.continuity.urgent_entry_pct:
            updated = s.policy.continuity.model_copy(update={"urgent_entry_pct": share})
            s.policy = s.policy.model_copy(update={"continuity": updated})
            s.version += 1
            s.log("whatif_rule", share=share)
        match turn:
            case 1 | 2 | 10:
                start = {1: 1, 2: 5, 10: 9}[turn]
                for number in range(start, start + 4):
                    review(f"C{number:02}")
            case 3:
                sponsor("first", 3)
            case 4:
                allocation.donate(s, "pool", "food", 2, 1)
            case 5:
                allocation.donate(s, "pool", "warm", 2, 1)
                sign("C03")
            case 6:
                review("C03", True)
                s.log("finding", case="C04", text=CORRECTION[locale])
                intake.stop(s, "owner-C04", "C04", True)
            case 7:
                allocation.donate(s, "pool", "care", 2, 2)
                allocation.donate(s, "pool", "cash", 5, 1)
            case 8:
                sign()
                if "first" in sponsors:
                    allocation.toggle(s, "first", sponsors["first"].id)
            case 9 | 15:
                # In a what-if run, a late parcel may have arrived immediately
                # after the scheduled receipts. Record its pickup before renewal.
                sign()
                allocation.advance_month(s)
                if turn == 15:
                    review("C01", True)
                    review("C13")
                    review("C14")
            case 11:
                intake.stop(s, "owner-C05", "C05")
                sponsor("second", 2)
            case 12:
                allocation.donate(s, "pool", "food", 2, 1)
            case 13:
                review("C12", True)
                allocation.donate(s, "pool", "cash", 1, 1)
            case 14:
                sign()
            case 16:
                # An independent witness records an offline request to pause.
                r = intake.lookup(s, offline["C06"])
                intake.suspend(s, r)
            case 17:
                for d in list(s.deposits.values()):
                    if d.left and s.gifts[d.gift].target == "C06" and not d.unrestricted:
                        allocation.open_to_pool(s, s.gifts[d.gift].member, d.id)
            case 18:
                allocation.donate(s, "pool", "care", 1, 1)
                sign("C14")
        if turn == at and item:
            s.log("whatif", item=item, units=units)
            allocation.donate(s, "whatif", item, units, 1)
        allocation.reconcile(s)
    return s
