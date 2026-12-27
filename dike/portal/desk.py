"""Read-only views over the transaction journal and the isolated case exercise."""

from collections import Counter, defaultdict
from urllib.parse import urlencode

from . import exercise
from .actions import number
from .casefiles import FILES
from .models import ITEMS, require
from .rulings import DECISIONS, RECONSIDERED

VIEWS = {
    "cases": ("逐案评审", "Case reviews"),
    "rounds": ("分配顺序", "Allocation order"),
    "stock": ("捐赠去向", "Gift ledger"),
    "history": ("全部流水", "All activity"),
}
EVENTS = {
    "gift_flow": ("调整新增模拟捐赠", "Simulated gift flow changed"),
    "settings": ("调整运行方式", "Run settings changed"),
    "consent": ("代办登记，待本人授权", "Assisted request awaiting consent"),
    "confirmed": ("本人授权", "Consent recorded"),
    "linked": ("本人接管申请", "Linked by applicant"),
    "declined": ("本人未授权", "Consent declined"),
    "submitted": ("送交评审", "Filed for review"),
    "decision": ("评审决定", "Decision"),
    "blocked": ("评审未完成", "Review on hold"),
    "interrupted": ("评审中断", "Review interrupted"),
    "withdrawn": ("申请撤回", "Withdrawn"),
    "paused": ("暂停资助", "Support paused"),
    "plan": ("登记捐赠", "Gift scheduled"),
    "paused_gift": ("捐赠暂停", "Giving paused"),
    "resumed_gift": ("恢复捐赠", "Giving resumed"),
    "deposit": ("捐赠到账", "Gift posted"),
    "unrestricted": ("捐赠人授权转入公共池", "Donor released to pool"),
    "queue": ("确定候选顺序", "Candidates ranked"),
    "reserve": ("锁定未来备款", "Future unit backed"),
    "allocate": ("分配到户", "Allocated"),
    "release": ("退回未领份额", "Unreceived unit released"),
    "receive": ("确认签收", "Receipt confirmed"),
    "period": ("进入新一期", "New period"),
    "ended": ("授权到期", "Term ended"),
    "due": ("备款转为待签收", "Backed unit became available"),
    "adopted": ("社区规则生效", "Rule adopted"),
    "finding": ("回访结果", "Follow-up finding"),
    "whatif": ("试投一笔物资", "Test donation"),
    "whatif_rule": ("试用规则调整", "Trial rule"),
    "skipped": ("需求已满足，跳过定向捐赠", "Need covered, skipped sponsorship"),
    "close": ("月末结算", "Month-end balance"),
}
KINDS = {
    "fund": ("核准", "Approved"),
    "bridge": ("临时救助", "Temporary aid"),
    "check": ("待补证", "Clarification"),
}
SOURCES = {
    "practice": ("流程演练", "Practice"),
    "model": ("外部大模型", "External model"),
    "chatgpt": ("ChatGPT", "ChatGPT"),
}
ROUTES = {
    "self": ("本人提交", "Self-filed"),
    "assisted": ("代办后本人确认", "Assisted, confirmed online"),
    "offline": ("代办与线下见证", "Assisted, confirmed in person"),
}
FOCUS = {
    1: "C03",
    2: "C06",
    3: "C06",
    4: "C02",
    5: "C03",
    6: "C03",
    7: "C01",
    8: "C06",
    9: "C01",
    10: "C10",
    11: "C05",
    12: "C09",
    13: "C12",
    14: "C09",
    15: "C01",
    16: "C06",
    17: "C06",
    18: "C01",
}


def compare(base, trial):
    def counts(s):
        out = Counter()
        for x in s.deliveries.values():
            if x.status != "released":
                out[(x.period, x.case)] += x.amount
        return out

    a, b = counts(base), counts(trial)
    return [(p, k, a[p, k], b[p, k]) for p, k in sorted(a.keys() | b.keys()) if a[p, k] != b[p, k]]


def exercise_view(q, en):
    step = number({"n": q.get("step", str(exercise.LAST))}, "n", exercise.LAST)
    share = number({"n": q.get("share", "25")}, "n", 100, 0)
    change = number({"n": q.get("change", str(step))}, "n", exercise.LAST)
    item = q.get("item", "")
    require(not item or item in ITEMS)
    units = number(q, "units", 20) if item else 0
    at = number({"n": q.get("at", str(change))}, "n", exercise.LAST) if item else 0
    scenario = dict(step=step)
    if item:
        scenario.update(item=item, units=units, at=at)
    if share != 25:
        scenario.update(share=share, change=change)
    s = exercise.replay(**scenario, en=en)
    trial = item != "" or share != 25
    baseline = exercise.replay(step, en=en) if trial else None
    return (
        s,
        scenario,
        dict(
            step=step,
            steps=exercise.STEPS,
            last=exercise.LAST,
            item=item,
            units=units,
            at=at,
            share=share,
            change=change,
            trial=trial,
            changes=compare(baseline, s) if trial else [],
            base_gap=sum(baseline.shortages().values()) if trial else 0,
        ),
    )


def balances(s):
    by_deposit = defaultdict(Counter)
    totals = Counter()
    for x in s.deliveries.values():
        if x.status != "released":
            by_deposit[x.deposit][x.status] += x.amount
    for d in s.deposits.values():
        tally = by_deposit[d.id]
        restricted = bool(s.gifts[d.gift].target and not d.unrestricted)
        tally["restricted" if restricted else "free"] = d.left
        if sum(tally.values()) != d.amount:
            raise ArithmeticError("Ledger is out of balance")
        tally["posted"] = d.amount
        totals.update(tally)
    return totals, by_deposit


def cutoff_notes(entry, en):
    """Explain only comparisons from the saved candidate list, using its original terms."""
    if not entry or entry.kind != "queue":
        return []
    d = entry.data
    people = d["candidates"]
    cut = d["capacity"]
    if len(people) <= cut:
        return [
            "Every candidate received one unit in this round."
            if en
            else "本轮余量足够，每个候选家庭都分到一份。"
        ]
    notes = []

    def add(zh, english):
        notes.append(english if en else zh)

    def pair(a, b, group, group_en, criteria):
        first, second = a["case"], b["case"]
        for key in criteria:
            if key == "finish":
                if (a["approved"] - a["given"] == 1) != (b["approved"] - b["given"] == 1):
                    add(
                        f"{group}中，{first} 只差最后一份，排在 {second} 前面。",
                        f"In the {group_en}, {first} needed just one more unit and preceded {second}.",
                    )
                    return
            elif a[key] != b[key]:
                if key == "age":
                    add(
                        f"{group}中，{first} 比 {second} 早获批 {a[key]-b[key]} 个月，顺位在前。",
                        f"In the {group_en}, {first} was approved {a[key]-b[key]} month(s) earlier than {second} and came first.",
                    )
                elif key == "continuing":
                    add(
                        f"{group}中，{first} 上月已有分配记录，按接续规则排在 {second} 前面。",
                        f"In the {group_en}, {first} was supported last month and preceded {second}.",
                    )
                elif key == "urgent":
                    add(
                        f"{group}中，{first} 的首份被标为急需，优先于 {second}。",
                        f"In the {group_en}, urgent case {first} preceded {second}.",
                    )
                else:
                    add(
                        f"{group}中，{first} 和 {second} 的前几项条件相同。{first} 的抽签数较小（{a[key]:.4f} < {b[key]:.4f}），排在前面。",
                        f"In the {group_en}, {first} and {second} tied on the preceding conditions. The lower draw placed {first} first ({a[key]:.4f} < {b[key]:.4f}).",
                    )
                return
        add(
            f"{group}中，{first} 和 {second} 完全同序，按登记顺序处理。",
            f"The {group_en} had a complete tie between {first} and {second}. Filing order broke it.",
        )

    if d["stage"] == 1:
        protected = [p for p in people if p["preferred"]]
        remaining = [p for p in people if p["urgent"] and p["first_time"] and not p["preferred"]]
        if protected and remaining:
            runner = min(remaining, key=lambda p: (-p["age"], p["draw"]))
            pair(protected[-1], runner, "新急户优先名额", "priority group", ["age", "draw"])
        if cut == len(protected):
            add(
                "所有可用份额都已分给优先组，本轮没有剩余的常规名额。",
                "Priority assignments used the entire batch. No regular slots remained.",
            )
        else:
            pair(
                people[cut - 1],
                people[cut],
                "最后一个常规名额",
                "regular queue",
                ["age", "continuing", "urgent", "draw"],
            )
            urgent_miss = next((row for row in people[cut + 1 :] if row["urgent"]), None)
            if urgent_miss:
                pair(
                    people[cut - 1],
                    urgent_miss,
                    "常规顺序",
                    "regular queue",
                    ["age", "continuing", "urgent", "draw"],
                )
    elif not d["stage"]:
        pair(people[cut - 1], people[cut], "未来备款", "reserve queue", ["urgent", "draw"])
    else:
        keys = (["finish"] if d["finish_first"] else []) + ["urgent", "age", "draw"]
        pair(people[cut - 1], people[cut], "本轮补足", "top-up queue", keys)
    return notes


def dashboard(path, s, q, en):
    lab = s is None
    scenario = {}
    extras = {}
    if lab:
        s, scenario, extras = exercise_view(q, en)
    view = q.get("view", "cases")
    require(view in VIEWS, status=404)
    key = q.get("id", "")
    require(len(key) <= 32, status=404)

    def url(section=None, focus="", **overrides):
        args = scenario | overrides
        section = section or view
        if section != "cases":
            args["view"] = section
        if focus != "":
            args["id"] = focus
        return path + ("?" + urlencode(args) if args else "")

    rows = list(s.requests.values())
    templates = {r.id: r.id for r in rows} if lab else s.live.actors if s.live else {}
    rounds = []
    logs = defaultdict(list)
    batches = defaultdict(list)
    awards = defaultdict(list)
    reviews = defaultdict(list)
    closed = Counter()
    for e in s.journal:
        if e.case:
            logs[e.case].append(e)
        if e.deposit:
            batches[e.deposit].append(e)
        if e.kind == "queue":
            rounds.append(e)
            for candidate in e.data["candidates"]:
                logs[candidate["case"]].append(e)
        elif e.kind in ("allocate", "reserve"):
            if e.data["queue"]:
                awards[e.data["queue"]].append(e)
            else:
                rounds.append(e)
                awards[e.seq].append(e)
        elif e.kind == "submitted":
            reviews[e.case].append(dict(file=e, decision=None, note=None))
        elif e.kind == "decision":
            if not reviews[e.case] or reviews[e.case][-1]["decision"]:
                reviews[e.case].append(dict(file=None, decision=None, note=None))
            mark = reviews[e.case][-1]
            mark["decision"] = e
            if e.case in templates and e.data["source"] == "chatgpt":
                ruling = (RECONSIDERED if len(reviews[e.case]) > 1 else DECISIONS)[templates[e.case]]
                mark["note"] = ruling.follow_up
        elif e.kind == "close":
            closed[e.period] += e.data["gap"]
    preferred = FOCUS.get(extras.get("step")) if lab else None
    chosen = s.requests.get(key or preferred) if view == "cases" else None
    if view == "cases" and not key and not chosen and rows:
        chosen = rows[-1]
    focus_round = None
    if view == "rounds" and rounds:
        focus_round = next((e for e in rounds if str(e.seq) == key), None) if key else rounds[-1]
    batch = None
    if view == "stock" and s.deposits:
        batch = s.deposits.get(key) if key else next(reversed(s.deposits.values()))
    if key:
        require(bool(chosen or focus_round or batch), status=404)
    titles = {r.id: FILES[templates[r.id]].title if r.id in templates else ITEMS[r.item] for r in rows}
    gaps = {r.id: max(0, r.result.units - s.quantity(r)) if r.state == "approved" else 0 for r in rows}
    totals, by_deposit = balances(s)
    return dict(
        s=s,
        view=view,
        views=VIEWS,
        events=EVENTS,
        source_names=SOURCES,
        route_names=ROUTES,
        kinds=KINDS,
        rows=rows,
        chosen=chosen,
        rounds=rounds,
        focus_round=focus_round,
        cutoff_notes=cutoff_notes(focus_round, en),
        logs=logs,
        batches=batches,
        batch=batch,
        awards=awards,
        reviews=reviews,
        titles=titles,
        review_count=sum(e.kind == "decision" for e in s.journal),
        closed=closed,
        totals=totals,
        by_deposit=by_deposit,
        gaps=gaps,
        gap=sum(gaps.values()),
        whole=len(s.journal),
        url=url,
        back=url(view, key),
        **extras,
    )
