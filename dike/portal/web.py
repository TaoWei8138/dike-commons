"""Loopback-only FastAPI UI for the synthetic, multi-account organization."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import actions, board, desk, intake, running
from .database import Database, LIFETIME, MANAGER
from .models import ITEMS, ROLES, STATUS, Problem, allowed, period_name, require

ROOT = Path(__file__).parent
TEMPLATES = Environment(
    loader=FileSystemLoader(ROOT / "templates"), autoescape=True, undefined=StrictUndefined
)
COOKIE = "dike_session"
PAGES = ("", "new", "handover", "gifts", "give", "community", "inbox", "account", "case", "update", "live")


def cookie(reply, key):
    reply.set_cookie(COOKIE, key, max_age=LIFETIME, httponly=True, samesite="strict")
    return reply


def render(request, name, context, status=200):
    en = request.cookies.get("dike_lang") == "en"
    ctx = dict(
        en=en,
        t=lambda zh, english: english if en else zh,
        l=lambda pair: pair[int(en)],
        roles=ROLES,
        items=ITEMS,
        statuses=(STATUS | {"queued": ("等待评审", "Pending review")})
        if getattr(context.get("s"), "live", None)
        else STATUS,
        nonce=lambda: secrets.token_hex(16),
        month=period_name,
        options=board.OPTIONS,
        counts=board.counts,
    )
    return HTMLResponse(TEMPLATES.get_template(name + ".html").render(ctx | context), status_code=status)


def create_app(path: Path, planner=None, *, worker=True, live_reviews=False):
    store = Database(path)

    def model_enabled(s):
        return bool(planner and (not s.demo or (live_reviews and s.live)))

    @asynccontextmanager
    async def lifespan(app):
        stop = asyncio.Event()

        async def simulate():
            while not stop.is_set():
                try:
                    await run_in_threadpool(store.run_private)
                except Exception:
                    logging.getLogger(__name__).error("Practice clock paused for this pass")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    pass

        async def run():
            while not stop.is_set():
                try:
                    worked = await run_in_threadpool(store.tick, planner, live_reviews)
                except Exception:
                    logging.getLogger(__name__).error("Monthly processing paused for this pass")
                    worked = False
                if not worked:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=2)
                    except TimeoutError:
                        pass

        tasks = [asyncio.create_task(run()), asyncio.create_task(simulate())] if worker else []
        yield
        stop.set()
        if tasks:
            await asyncio.gather(*tasks)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.state.store = store

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "X-Dike-Portal": "1",
                "Cache-Control": "no-store",
                "Referrer-Policy": "same-origin",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            }
        )
        return response

    @app.exception_handler(Problem)
    async def issue(request, exc):
        return render(request, "issue", dict(message=exc.text), exc.status)

    @app.get("/assets/{asset}")
    def asset(asset: str):
        types = {
            "portal.css": "text/css",
            "desk.css": "text/css",
            "live.css": "text/css",
            "live.js": "text/javascript",
            "app.js": "text/javascript",
            "commons.svg": "image/svg+xml",
            "mark.svg": "image/svg+xml",
        }
        require(asset in types, status=404)
        return Response((ROOT / "static" / asset).read_bytes(), media_type=types[asset])

    @app.get("/status")
    def status(request: Request):
        with store.transaction(False) as db:
            auth = store.session(db, request.cookies.get(COOKIE, ""))
            if not auth or not auth["room"]:
                return JSONResponse({"version": -1})
            v = db.execute("SELECT version FROM spaces WHERE room=?", (auth["room"],)).fetchone()[0]
            return {"version": v, "member": auth["member"]}

    def common(db, session, s):
        who = session["member"]
        role = s.members[who]
        username = db.execute("SELECT login FROM accounts WHERE member=?", (who,)).fetchone()
        return dict(
            csrf=session["csrf"],
            s=s,
            me=who,
            role=role,
            user=username[0] if username else "",
            model=model_enabled(s),
            budget=bool(planner and (planner.stopped or planner.calls >= planner.settings.max_calls)),
            notes=s.inbox.get(who, [])[::-1],
            mine=[r for r in reversed(s.requests.values()) if who in (r.owner, r.helper)],
            gifts=[g for g in reversed(s.gifts.values()) if who == g.member],
            listed=[
                r
                for r in s.requests.values()
                if r.listed
                and r.state == "approved"
                and not s.direct_paid(r)
                and s.quantity(r) < r.result.units
                and not any(g.target == r.id and g.running and g.until >= s.period for g in s.gifts.values())
            ],
        )

    def post(request, form):
        raw = request.cookies.get(COOKIE, "")
        action = form.get("action", "")
        login = form.get("login", "").strip().casefold()
        if action in ("login", "register", "manager-login"):
            with store.transaction(False) as db:
                auth = store.session(db, raw)
                require(auth and not auth["room"] and auth["csrf"] == form.get("csrf"), status=403)
            store.limit(MANAGER if action == "manager-login" else login)
        with store.transaction() as db:
            session = store.session(db, raw)
            store.consume(db, session, form.get("csrf", ""), form.get("nonce", ""))
            room = session["room"]
            home = RedirectResponse("/", 303)
            if action == "logout":
                return cookie(home, store.new_session(db, raw))
            if action == "open-run":
                allowed(room != "shared")
                member = session["member"]
                if not room:
                    room, member = store.demo(db)
                s, _ = store.read(db, room)
                if not s.live:
                    running.enter(s, request.cookies.get("dike_lang") == "en")
                    store.save(db, room, s)
                return cookie(RedirectResponse("/live", 303), store.new_session(db, raw, room, member))
            if action == "manager-login":
                allowed(not room)
                member = store.authenticate_manager(db, form.get("access", ""))
                return cookie(RedirectResponse("/manage", 303), store.new_session(db, raw, "shared", member))
            if action in ("login", "register", "demo"):
                allowed(not room)
                if action == "demo":
                    room, member = store.demo(db)
                else:
                    room = "shared"
                    member = store.authenticate(
                        db, login, form.get("password", ""), form.get("role"), action == "register"
                    )
                return cookie(home, store.new_session(db, raw, room, member))
            if action == "lang":
                lang = form.get("lang")
                require(lang in ("zh", "en"))
                back = form.get("back", "/")
                require(
                    back.partition("?")[0] in ("/", "/manage", "/manage/cases", "/manage/practice", "/live")
                )
                home = RedirectResponse(back, 303)
                home.set_cookie("dike_lang", lang, max_age=31536000, httponly=True, samesite="strict")
                return home
            allowed(room and session["member"] != MANAGER)
            s, version = store.read(db, room)
            who = session["member"]
            if action in ("live-submit", "live-donate", "live-receive"):
                allowed(s.demo and s.live)
                require(
                    form.get("period") == str(s.period),
                    "月份已经改变，请重新核对。",
                    "A new month has started. Review again.",
                    409,
                )
                actor = running.participant(s, "donor" if action == "live-donate" else "applicant")
                if action == "live-receive":
                    r = s.own(actor, form.get("id"))
                    require(form.get("revision") == str(r.version), status=409)
                command = action.removeprefix("live-")
                if command == "submit":
                    require(
                        form.get("review_mode") == ("model" if model_enabled(s) else "practice"),
                        "评审方式已变更，请刷新。",
                        "Review mode changed. Please refresh.",
                        409,
                    )
                _, flash = actions.handle(s, actor, form | {"action": command}, model_enabled(s))
                if command == "submit":
                    flash = {"message": ["申请已送入待审队列。", "Your application is in the queue."]}
                if command == "receive":
                    flash = {"message": ["已签收，回执已送达捐赠人。", "Receipt sent to the donor."]}
                store.save(db, room, s)
                db.execute(
                    "UPDATE sessions SET flash=? WHERE digest=?", (json.dumps(flash), session["digest"])
                )
                return RedirectResponse("/live", 303)
            if action == "run":
                running.control(s, form)
                store.save(db, room, s)
                return RedirectResponse("/live", 303)
            if action == "switch":
                role = form.get("role")
                allowed(s.demo and role in ROLES)
                member = next(m for m, v in s.members.items() if v == role and not m.startswith("sim:"))
                if form.get("go"):
                    allowed(s.live)
                    go = form["go"]
                    allowed(
                        go
                        in {
                            "applicant": ("new", "mine", "receive"),
                            "donor": ("give", "gifts"),
                            "helper": ("new",),
                            "witness": ("handover",),
                        }[role]
                    )
                    if go == "receive":
                        r = s.own(member, form.get("id"))
                        go = "case/" + r.id
                    home = RedirectResponse("/" + ("" if go == "mine" else go), 303)
                return cookie(home, store.new_session(db, raw, room, member))
            if action == "inspect":
                allowed(s.members[who] in ("applicant", "witness"))
                code = actions.field(form, "code")
                r = intake.lookup(s, code)
                ctx = common(db, session, s)
                return render(
                    request,
                    "workspace",
                    ctx | dict(version=version, page="inspect", r=r, code=code, flash={}),
                )
            if action in ("submit", "change", "accept", "resume-offline"):
                require(
                    form.get("review_mode") == ("model" if model_enabled(s) else "practice"),
                    "评审方式已变更，请刷新。",
                    "Review mode changed. Please refresh.",
                    409,
                )
            if action in ("pause", "withdraw", "change", "retry", "receive", "renew-code"):
                r = s.related(who, form.get("id"))
                require(
                    form.get("revision") == str(r.version),
                    "申请已更新，请刷新。",
                    "The request changed. Reload.",
                    409,
                )
            if action in (
                "donate",
                "open-to-pool",
                "advance",
                "submit",
                "accept",
                "change",
                "receive",
                "receive-offline",
                "resume-offline",
                "pause-offline",
                "pause",
                "withdraw",
                "toggle",
            ):
                require(
                    form.get("period") == str(s.period),
                    "已进入新一期，请重新确认。",
                    "A new period started. Please confirm again.",
                    409,
                )
            path, flash = actions.handle(s, who, form, model_enabled(s))
            store.save(db, room, s)
            db.execute("UPDATE sessions SET flash=? WHERE digest=?", (json.dumps(flash), session["digest"]))
            return RedirectResponse(path, 303)

    @app.post("/action")
    async def action(request: Request):
        require(
            request.headers.get("origin", str(request.base_url).rstrip("/"))
            == str(request.base_url).rstrip("/"),
            status=403,
        )
        require(request.headers.get("sec-fetch-site", "same-origin") in ("same-origin", "none"), status=403)
        require(
            request.headers.get("content-type", "").split(";")[0] == "application/x-www-form-urlencoded",
            status=415,
        )
        data = bytearray()
        async for chunk in request.stream():
            require(len(data) + len(chunk) <= 24000, status=413)
            data.extend(chunk)
        try:
            fields = parse_qsl(data.decode(), keep_blank_values=True, max_num_fields=32, errors="strict")
        except (ValueError, UnicodeError):
            raise Problem("表单编码不正确。", "Invalid form encoding.")
        form = dict(fields)
        require(len(form) == len(fields))
        return await run_in_threadpool(post, request, form)

    @app.get("/manage")
    @app.get("/manage/cases")
    @app.get("/manage/practice")
    def management(request: Request):
        path = request.url.path
        raw = request.cookies.get(COOKIE, "")
        lab = path == "/manage/cases"
        with store.transaction() as db:
            auth = store.session(db, raw)
            fresh = not auth
            if fresh:
                raw = store.new_session(db, raw)
                auth = store.session(db, raw)
            room = auth["room"]
            manager = auth["member"] == MANAGER
            ctx = dict(
                csrf=auth["csrf"],
                lab=lab,
                manager=manager,
                personal=bool(room and room != "shared"),
                signed=bool(room),
                back=path,
                model=bool(planner),
                access_file=store.manager_file.name,
            )
            state = None
            if not lab:
                if path == "/manage/practice":
                    allowed(ctx["personal"])
                elif not manager:
                    reply = render(request, "manager_login", ctx)
                    return cookie(reply, raw) if fresh else reply
                state, version = store.read(db, room)
                ctx.update(model=model_enabled(state))
                ctx.update(version=version, me=auth["member"])
        result = desk.dashboard(path, state, request.query_params, request.cookies.get("dike_lang") == "en")
        reply = render(request, "desk", ctx | result)
        return cookie(reply, raw) if fresh else reply

    @app.get("/")
    @app.get("/{page}")
    @app.get("/{page}/{key}")
    def view(request: Request, page: str = "", key: str = ""):
        require(page in PAGES and bool(key) == (page in ("case", "update")), status=404)
        raw = request.cookies.get(COOKIE, "")
        with store.transaction() as db:
            auth = store.session(db, raw)
            fresh = not auth
            if fresh:
                raw = store.new_session(db, raw)
                auth = store.session(db, raw)
            if not auth["room"]:
                reply = render(
                    request,
                    "start" if page == "live" else "welcome",
                    dict(csrf=auth["csrf"], model=bool(planner)),
                )
                return cookie(reply, raw) if fresh else reply
            if auth["member"] == MANAGER:
                allowed(not page)
                return RedirectResponse("/manage", 303)
            s, version = store.read(db, auth["room"])
            ctx = common(db, auth, s)
            if page == "live":
                allowed(s.demo)
                if not s.live:
                    return render(request, "start", dict(csrf=auth["csrf"], model=False))
                ctx.update(running.context(s), back="/live", flash=json.loads(auth["flash"] or "{}"))
                if auth["flash"] and not request.headers.get("x-live-refresh"):
                    db.execute("UPDATE sessions SET flash='' WHERE digest=?", (auth["digest"],))
                reply = render(request, "live", ctx | dict(version=version))
                return reply
            if page in ("new", "give", "gifts", "update", "handover"):
                allowed(
                    ctx["role"]
                    in {
                        "new": ("helper", "applicant"),
                        "give": ("donor",),
                        "gifts": ("donor",),
                        "update": ("applicant",),
                        "handover": ("applicant", "witness"),
                    }[page]
                )
            r = s.related(auth["member"], key) if key else None
            if page == "update":
                s.own(auth["member"], key)
            flash = json.loads(auth["flash"] or "{}")
            if auth["flash"]:
                db.execute("UPDATE sessions SET flash='' WHERE digest=?", (auth["digest"],))
        return render(request, "workspace", ctx | dict(page=page, version=version, r=r, flash=flash, code=""))

    return app
