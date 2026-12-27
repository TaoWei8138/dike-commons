"""Command handlers accept only operations authorized for the signed-in member."""

from . import allocation, board, intake
from .models import ROLES, ITEMS, allowed, require


def field(form, name, limit=120, minimum=1):
    value = form.get(name, "").strip()
    require(
        minimum <= len(value) <= limit,
        "请检查必填内容与字数。",
        "Check the required fields and their lengths.",
    )
    return value


def number(form, name, maximum, minimum=1):
    raw = form.get(name, "")
    require(
        raw.isascii() and raw.isdecimal() and len(raw) <= 5 and minimum <= int(raw) <= maximum,
        f"请输入 {minimum} 至 {maximum} 之间的整数。",
        f"Enter a whole number from {minimum} to {maximum}.",
    )
    return int(raw)


def ack(form):
    require(
        form.get("agree") == "yes",
        "请先确认授权和演练范围。",
        "Confirm consent and the simulation terms first.",
    )


def handle(s, who, form, model):
    action = form.get("action")
    key = form.get("id", "")
    role = s.members[who]
    flash = {}
    path = "/"
    if action in ("submit", "change"):
        ack(form)
        require(
            not model or form.get("model_ok") == "yes",
            "请确认同意把虚构内容送至模型服务。",
            "Confirm sending fictional content to the model service.",
        )
        data = dict(
            item=field(form, "item"),
            units=number(form, "units", 3),
            months=number(form, "months", 3),
            statement=field(form, "statement", 1000, 5),
            evidence=field(form, "evidence", 500, 0),
            urgent=form.get("urgent") == "yes",
            listed=form.get("listed") == "yes",
        )
        if action == "change":
            require(key)
            s.own(who, key)
        r, code = intake.submit(s, who, data, model, key if action == "change" else "")
        path = "/case/" + r.id
        if code:
            flash = {"handover": code}
    elif action == "renew-code":
        r = s.related(who, key)
        allowed(r.helper == who and r.state == "consent")
        flash = {"handover": intake.issue_code(r)}
        path = "/case/" + r.id
    elif action in ("accept", "decline"):
        accepted = action == "accept"
        if accepted:
            ack(form)
            require(
                not model or form.get("model_ok") == "yes",
                "请确认模型服务授权。",
                "Confirm use of the model service.",
            )
        else:
            allowed(role == "applicant")
        r, code = intake.confirm(s, who, field(form, "code"), model, accepted, form.get("listed") == "yes")
        if code:
            flash = {"offline": code}
        elif r.owner == who:
            path = "/case/" + r.id
        else:
            flash = {"message": ["已取消代办申请。", "Assisted request canceled."]}
    elif action == "thank":
        r = s.own(who, key)
        intake.thank(s, r)
        path = "/case/" + r.id
    elif action in ("receive-offline", "pause-offline", "thank-offline", "resume-offline"):
        ack(form)
        allowed(role == "witness")
        r = intake.lookup(s, field(form, "code"))
        allowed(r.witness and not r.owner and r.helper != who)
        require(
            str(r.version) == form.get("revision"),
            "申请已变化，请重新核对。",
            "This request has changed. Please review again.",
            409,
        )
        if action == "receive-offline":
            allocation.receive(s, r)
            flash = {"message": ["已记录本人线下签收。", "In-person receipt recorded."]}
        elif action == "thank-offline":
            intake.thank(s, r)
            flash = {"message": ["已转达感谢。", "Thanks sent."]}
        elif action == "pause-offline":
            intake.suspend(s, r)
            flash = {"message": ["已记录本人暂停，查询码仍可使用。", "Paused. The private code still works."]}
        else:
            require(r.state in ("paused", "ended", "blocked", "check") and not s.pending(r))
            require(not model or form.get("model_ok") == "yes")
            extra = field(form, "evidence", 500, 5 if r.state == "check" else 0)
            if extra:
                r.evidence = extra
            if r.result:
                r.reasons.append(r.result.reason)
            r.version += 1
            r.start = s.period
            r.until = 0
            r.previous = 0
            r.result = None
            r.reviewer = ""
            r.listed = False
            s.event(
                r,
                "本人经线下回读重新确认原申请。",
                "Applicant confirmed the original request again in person.",
            )
            intake.enqueue(s, r, model)
            flash = {"message": ["本人已重新确认并送审。", "Confirmed and resubmitted."]}
    elif action in ("pause", "withdraw", "receive", "retry"):
        if action == "receive":
            ack(form)
            allocation.receive(s, s.own(who, key))
        elif action == "retry":
            r = s.own(who, key)
            require(model and r.state == "blocked")
            intake.enqueue(s, r, True)
        else:
            intake.stop(s, who, key, action == "withdraw")
        path = "/case/" + key
    elif action == "donate":
        ack(form)
        item = field(form, "item")
        require(item in ITEMS)
        g = allocation.donate(
            s, who, item, number(form, "units", 100), number(form, "months", 6), form.get("target", "")
        )
        flash = {"message": [f"捐赠 {g.id} 已记入本期模拟账本。", f"Gift {g.id} has been posted."]}
        path = "/gifts"
    elif action == "open-to-pool":
        ack(form)
        allocation.open_to_pool(s, who, key)
        path = "/gifts"
    elif action == "toggle":
        g = s.gifts.get(key)
        allowed(g and g.member == who)
        require(str(int(g.running)) == form.get("running"), status=409)
        allocation.toggle(s, who, key)
        path = "/gifts"
    elif action == "propose":
        board.propose(
            s,
            who,
            field(form, "title", 64),
            field(form, "reason", 600, 5),
            field(form, "field"),
            number(form, "value", 100, 0),
        )
        path = "/community"
    elif action == "vote":
        require(form.get("vote") in ("yes", "no"))
        board.vote(s, who, key, field(form, "phase"), form["vote"] == "yes")
        path = "/community"
    elif action == "comment":
        p = s.proposals.get(key)
        require(p and p.phase in ("open", "confirm"))
        p.comments.append((ROLES[role][1], field(form, "comment", 400)))
        path = "/community"
    elif action == "read":
        for n in s.inbox.get(who, []):
            n.seen = True
        path = "/inbox"
    elif action == "advance":
        allowed(s.demo and not s.live)
        require(str(s.period) == form.get("period"))
        allocation.advance_month(s)
    else:
        require(False)
    return path, flash
