"""Role boundaries, monthly accounting and real HTTP form journeys for the local pilot."""

import json
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from random import Random
from unittest.mock import Mock

from dike.llm import Unavailable
from dike.portal import actions, allocation, board, desk, exercise, intake, running
from dike.portal.database import Database
from dike.portal.models import Problem, Space
from dike.renewal import Decisions, Resolution

try:
    from fastapi.testclient import TestClient
    from dike.portal.web import create_app
except ImportError:
    TestClient = None

MEMBERS = {"A": "applicant", "B": "applicant", "H": "helper", "D": "donor", "E": "donor", "W": "witness"}
DATA = dict(
    item="food", units=2, months=3, urgent=False, statement="Lost temporary shift.", evidence="", listed=True
)


class Journeys(unittest.TestCase):
    def setUp(self):
        self.s = Space(members=MEMBERS, lottery=33)

    def apply(self, who="A", model=False, **fields):
        return intake.submit(self.s, who, DATA | fields, model)[0]

    def test_live_batch_ranks_everyone_before_spending_and_never_votes_for_simulated_members(self):
        s = Space(demo=True, members={"A": "applicant", "D": "donor", "H": "helper", "W": "witness"})
        running.enter(s)
        own, _ = intake.submit(s, "A", DATA)
        allocation.donate(s, "D", "food", 1, 1)
        running.review(s)
        first = next(e for e in s.journal if e.kind == "queue")
        self.assertGreater(first.seq, max(e.seq for e in s.journal if e.kind == "decision"))
        eligible = {r.id for r in s.requests.values() if r.state == "approved" and r.item == "food"}
        self.assertGreater(len(eligible), 1)
        self.assertEqual(eligible, {row["case"] for row in first.data["candidates"]})
        self.assertEqual(own.reviewer, "practice")
        proposal = board.propose(s, "A", "Share", "Try another share", "urgent_entry_pct", 42)
        board.vote(s, "A", proposal.id, "open", True)
        self.assertEqual(set(proposal.eligible), {"A", "D", "H", "W"})

    def test_unattended_clock_keeps_going_and_reconciles_after_six_months(self):
        s = Space(demo=True, members={"A": "applicant", "D": "donor"})
        running.enter(s, en=True)
        rng = Random(36)
        start = s.period
        for tick in range(97):
            running.pulse(s, now=tick, rng=rng)
            allocation.reconcile(s)
        self.assertTrue(s.live.running)
        self.assertEqual(s.period, start + 6)
        self.assertEqual(s.live.next_tick, 96 + 300)
        self.assertEqual(s.live.arrivals, 3 + 97 // 3)
        self.assertTrue(any(e.kind == "finding" for e in s.journal))
        self.assertTrue(any(e.kind == "receive" for e in s.journal))
        self.assertTrue(any(e.kind == "close" for e in s.journal))
        view = desk.dashboard("/manage/practice", s, {}, True)
        self.assertTrue(any(len(v) > 1 for v in view["reviews"].values()))
        running.control(s, {"op": "accelerate"})
        self.assertEqual(running.cadence(s.live), 6)

    def test_pending_assistance_is_not_an_award_and_authorization_is_one_use(self):
        r, first = intake.submit(self.s, "H", DATA)
        allocation.donate(self.s, "D", "food", 2, 1)
        self.assertEqual(self.s.quantity(r), 0)
        code = intake.issue_code(r)
        with self.assertRaises(Problem):
            intake.lookup(self.s, first)
        for role in ("H", "D"):
            with self.assertRaises(Problem):
                intake.confirm(self.s, role, code, False, True)
        intake.confirm(self.s, "A", code, False, True)
        self.assertEqual(self.s.quantity(r), 2)
        self.assertFalse(r.listed)
        with self.assertRaises(Problem):
            intake.confirm(self.s, "B", code, False, True)
        with self.assertRaises(Problem):
            intake.stop(self.s, "H", r.id, True)
        with self.assertRaises(Problem):
            self.s.own("H", r.id)
        allocation.receive(self.s, r)
        self.assertEqual(self.s.status(r), "received")
        self.assertIn("received", self.s.inbox["D"][-1].text[1])

    def test_private_witness_code_is_separate_and_expires_on_link(self):
        r, code = intake.submit(self.s, "H", DATA)
        r, new = intake.confirm(self.s, "W", code, False, True)
        self.assertNotEqual(new, code)
        self.assertFalse(r.owner)
        with self.assertRaises(Problem):
            intake.lookup(self.s, code)
        with self.assertRaises(Problem):
            intake.confirm(self.s, "W", new, False, True)
        intake.confirm(self.s, "B", new, False, True)
        self.assertEqual(r.owner, "B")
        with self.assertRaises(Problem):
            intake.lookup(self.s, new)

    def test_decline_and_duplicate_item_leave_no_second_award(self):
        r, code = intake.submit(self.s, "H", DATA)
        intake.confirm(self.s, "A", code, False, False)
        self.assertEqual(r.state, "withdrawn")
        self.assertFalse(r.result)
        original = self.apply()
        with self.assertRaises(Problem):
            self.apply()
        allocation.donate(self.s, "D", "cash", 2, 1)
        allocation.receive(self.s, original)
        intake.stop(self.s, "A", original.id, True)
        with self.assertRaises(Problem):
            self.apply()
        allocation.advance_month(self.s)
        self.apply()

    def test_private_thanks_and_offline_pause_require_fresh_consent(self):
        r, code = intake.submit(self.s, "H", DATA)
        r, private = intake.confirm(self.s, "W", code, False, True)
        allocation.donate(self.s, "D", "food", 2, 1)
        form = dict(action="thank-offline", revision=str(r.version), code=private)
        with self.assertRaises(Problem):
            actions.handle(self.s, "W", form, False)
        form["agree"] = "yes"
        with self.assertRaises(Problem):
            actions.handle(self.s, "H", form, False)
        actions.handle(self.s, "W", form, False)
        self.assertTrue(r.thanked)
        self.assertIn("thanked", self.s.inbox["H"][-1].text[1])
        with self.assertRaises(Problem):
            actions.handle(self.s, "W", form, False)
        actions.handle(self.s, "W", form | dict(action="pause-offline"), False)
        self.assertEqual((r.state, self.s.quantity(r)), ("paused", 0))
        with self.assertRaises(Problem):
            actions.handle(self.s, "W", form | dict(action="resume-offline"), False)
        actions.handle(self.s, "W", form | dict(action="resume-offline", revision=str(r.version)), False)
        self.assertEqual((r.state, self.s.quantity(r)), ("approved", 2))
        actions.handle(self.s, "W", form | dict(action="receive-offline", revision=str(r.version)), False)
        self.assertEqual(self.s.status(r), "received")
        self.assertFalse(any("thanked" in note.text[1] for note in self.s.inbox["D"]))

    def test_sponsor_handoff_and_general_stock_never_double_charge(self):
        r = self.apply(units=1)
        first = allocation.donate(self.s, "D", "food", 1, 3, r.id)
        allocation.receive(self.s, r)
        allocation.toggle(self.s, "D", first.id)
        allocation.advance_month(self.s)
        self.assertEqual(self.s.quantity(r), 0)
        second = allocation.donate(self.s, "E", "food", 1, 2, r.id)
        self.assertEqual(self.s.quantity(r), 1)
        with self.assertRaises(Problem):
            allocation.toggle(self.s, "D", first.id)
        allocation.toggle(self.s, "E", second.id)
        allocation.toggle(self.s, "D", first.id)
        self.assertEqual(len(self.s.deposits), 2)
        allocation.advance_month(self.s)
        self.assertEqual(self.s.quantity(r), 1)
        self.assertEqual(len(self.s.deposits), 3)
        allocation.advance_month(self.s)
        self.assertEqual(r.state, "ended")

    def test_late_unreceived_goods_can_be_returned_after_a_term_ends(self):
        a = self.apply(units=1, months=1)
        allocation.donate(self.s, "D", "food", 1, 1)
        b = self.apply("B")
        allocation.advance_month(self.s)
        self.assertEqual(a.state, "ended")
        self.assertTrue(self.s.pending(a))
        intake.stop(self.s, "A", a.id)
        self.assertEqual(self.s.quantity(b), 1)
        self.assertFalse(self.s.pending(a))

    def test_offline_clarification_after_model_review_returns_to_queue(self):
        r, code = intake.submit(self.s, "H", DATA, True)
        r, private = intake.confirm(self.s, "W", code, True, True)
        intake.resolve(
            self.s,
            intake.lease(self.s),
            Resolution(
                id="N100", kind="check", units=0, months=0, urgent=False, reason="Do you have other supplies?"
            ),
        )
        form = dict(
            action="resume-offline", revision=str(r.version), code=private, agree="yes", model_ok="yes"
        )
        with self.assertRaises(Problem):
            actions.handle(self.s, "W", form, True)
        actions.handle(self.s, "W", form | dict(evidence="No other supplies."), True)
        self.assertEqual(r.state, "queued")
        packet = intake.packet(intake.lease(self.s))
        self.assertEqual(packet["additional_statement"], "No other supplies.")
        self.assertEqual(packet["A"], "unverified")
        self.assertNotIn(private, json.dumps(packet))

    def test_cash_commitment_is_not_a_pledge_or_a_double_debit(self):
        r = self.apply()
        recurring = allocation.donate(self.s, "D", "cash", 4, 3)
        self.assertEqual(len(self.s.deposits), 1)
        self.assertEqual(self.s.quantity(r), 2)
        self.assertEqual(self.s.quantity(r, self.s.period + 1), 1)
        allocation.receive(self.s, r)
        allocation.toggle(self.s, "D", recurring.id)
        allocation.advance_month(self.s)
        self.assertEqual(len(self.s.deposits), 1)
        self.assertEqual(self.s.quantity(r), 2)
        self.assertEqual(sum(d.left for d in self.s.deposits.values()), 0)
        allocation.reconcile(self.s)

    def test_release_redistributes_only_unrestricted_unreceived_units(self):
        a = self.apply()
        allocation.donate(self.s, "D", "food", 1, 1, a.id)
        allocation.donate(self.s, "D", "food", 1, 1)
        b = self.apply("B")
        intake.stop(self.s, "A", a.id)
        self.assertEqual(self.s.quantity(b), 1)
        self.assertEqual(self.s.quantity(a), 0)
        self.assertEqual(sum(d.left for d in self.s.deposits.values()), 1)
        d = next(d for d in self.s.deposits.values() if d.left)
        with self.assertRaises(Problem):
            allocation.open_to_pool(self.s, "E", d.id)
        allocation.open_to_pool(self.s, "D", d.id)
        self.assertEqual(self.s.quantity(b), 2)
        self.assertEqual(d.left, 0)
        with self.assertRaises(Problem):
            allocation.open_to_pool(self.s, "D", d.id)
        allocation.reconcile(self.s)

    def test_participants_vote_twice_and_no_new_member_changes_electorate(self):
        self.s.members = {"A": "applicant", "H": "helper", "D": "donor"}
        p = board.propose(self.s, "H", "Entry", "Protect urgent first units", "urgent_entry_pct", 50)
        board.vote(self.s, "A", p.id, "open", True)
        self.s.members["B"] = "applicant"
        with self.assertRaises(Problem):
            board.vote(self.s, "B", p.id, "open", True)
        for voter in ("H", "D"):
            board.vote(self.s, voter, p.id, "open", True)
        self.assertEqual(p.phase, "confirm")
        self.assertEqual(len(p.trial), 2)
        self.assertEqual(self.s.policy.continuity.urgent_entry_pct, 25)
        with self.assertRaises(Problem):
            board.vote(self.s, "D", p.id, "open", True)
        for voter in ("A", "H", "D"):
            board.vote(self.s, voter, p.id, "confirm", True)
        self.assertEqual(self.s.policy.continuity.urgent_entry_pct, 50)
        self.assertEqual(p.phase, "adopted")

    def test_paused_model_job_cannot_overwrite_a_later_decision(self):
        r = self.apply(model=True)
        job = intake.lease(self.s)
        intake.stop(self.s, "A", r.id)
        reply = Resolution(
            id="N100", kind="fund", units=1, months=1, urgent=True, reason="One month of support."
        )
        intake.resolve(self.s, job, reply)
        self.assertEqual(r.state, "paused")
        self.assertIsNone(r.result)

    def test_model_payload_omits_role_alias_and_history_and_caps_consent(self):
        r = self.apply(model=True, units=1)
        body = intake.packet(r)
        self.assertFalse({"owner", "helper", "role", "events", "witness", "handover"} & body.keys())
        planner = Mock()
        planner.request.return_value = Decisions(
            reviews=(Resolution(id="N100", kind="fund", units=2, months=2, urgent=True, reason="Too much"),)
        )
        with self.assertRaises(ValueError):
            intake.decision(r, planner)


class CaseExercise(unittest.TestCase):
    def test_all_judgments_match_filed_amounts_and_preserve_consent(self):
        s = exercise.replay()
        self.assertEqual(len(s.requests), 14)
        filed = {}
        verdicts = []
        for e in s.journal:
            if e.kind == "submitted":
                filed[e.case] = e.data
            if e.kind == "decision":
                f = filed[e.case]
                self.assertLessEqual(e.data["units"], f["units"])
                self.assertLessEqual(e.data["months"], f["months"])
                self.assertEqual(e.data["source"], "chatgpt")
                self.assertTrue(e.data["reason"])
                verdicts.append((e.case, e.data["kind"]))
        self.assertEqual(len(verdicts), 17)
        self.assertEqual([v for k, v in verdicts if k == "C03"], ["bridge", "fund"])
        self.assertEqual([v for k, v in verdicts if k == "C12"], ["check", "fund"])
        self.assertEqual(s.requests["C04"].state, "withdrawn")
        self.assertFalse(s.deliveries_for(s.requests["C04"]))
        self.assertEqual(s.quantity(s.requests["C03"], exercise.START), 2)
        self.assertEqual(s.requests["C02"].result.units, 1)
        self.assertEqual(s.requests["C10"].result.units, 2)

    def test_later_information_never_enters_an_earlier_file(self):
        prefix = exercise.replay(5)
        self.assertEqual(len(prefix.requests), 8)
        self.assertEqual(prefix.requests["C03"].result.kind, "bridge")
        self.assertEqual(prefix.requests["C04"].state, "check")
        self.assertFalse(any(e.kind == "finding" for e in prefix.journal))

        def snapshot(s):
            return [e.model_dump(exclude={"at"}) for e in s.journal if e.step <= 5]

        self.assertEqual(snapshot(prefix), snapshot(exercise.replay()))
        self.assertEqual(snapshot(prefix), snapshot(exercise.replay(share=75, change=12)))

    def test_counterfactual_changes_real_queue_without_altering_decisions(self):
        def trial(**kw):
            return desk.dashboard("/manage/cases", None, {"step": "12", "view": "rounds", **kw}, False)

        original = trial()
        changed = trial(share="75")

        def winners(v):
            return [e.case for e in v["awards"][v["focus_round"].seq]]

        self.assertEqual(winners(original), ["C11", "C02"])
        self.assertEqual(winners(changed), ["C11", "C09"])
        self.assertEqual(trial(share="50")["changes"], [])
        extra = trial(item="food", units="2")
        self.assertEqual((original["gap"], changed["gap"], extra["gap"]), (5, 5, 3))
        self.assertEqual([k for _, k, _, _ in extra["changes"]], ["C08", "C09"])
        for v in (changed, extra):
            self.assertEqual([r.result for r in v["rows"]], [r.result for r in original["rows"]])

    def test_gift_conservation_and_historical_shortage(self):
        before = exercise.replay(16)
        after = exercise.replay(17)
        self.assertEqual(desk.balances(before)[0]["restricted"], 1)
        self.assertEqual(desk.balances(after)[0]["restricted"], 0)
        self.assertEqual(desk.balances(before)[0]["posted"], desk.balances(after)[0]["posted"])
        s = exercise.replay()
        data = desk.dashboard("/manage/cases", None, {}, False)
        ledger = data["totals"]
        self.assertEqual((ledger["posted"], ledger["ready"], ledger["received"]), (20, 1, 19))
        self.assertEqual(data["closed"][s.period - 1], 5)
        self.assertEqual(data["gap"], 2)

    def test_every_queue_is_the_order_used_for_assignments_even_on_alternate_gifts(self):
        for at in range(1, exercise.LAST + 1):
            for item in ("cash", "food", "warm", "care"):
                with self.subTest(at=at, item=item):
                    s = exercise.replay(item=item, units=6, at=at, share=75, change=at)
                    queues = {}
                    for n, e in enumerate(s.journal, 1):
                        self.assertEqual(e.seq, n)
                        self.assertIn(e.kind, desk.EVENTS)
                        if e.kind == "queue":
                            queues[e.seq] = [c["case"] for c in e.data["candidates"][: e.data["capacity"]]]
                        elif e.kind in ("allocate", "reserve"):
                            self.assertEqual(e.data["before"] - e.data["units"], e.data["left"])
                            if e.data["queue"]:
                                self.assertEqual(e.case, queues[e.data["queue"]].pop(0))
                            else:
                                self.assertEqual(e.case, s.gifts[e.gift].target)
                    self.assertFalse(any(queues.values()))
                    allocation.reconcile(s)
                    desk.balances(s)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.sqlite3"
        self.store = Database(self.path)
        self.planner = Mock(stopped=False, calls=0)
        self.planner.settings.max_calls = 1
        with self.store.transaction() as db:
            s, _ = self.store.read(db, "shared")
            s.members.update(MEMBERS)
            self.r = intake.submit(s, "A", DATA, True)[0]
            self.store.save(db, "shared", s)

    def state(self):
        with self.store.transaction(False) as db:
            return self.store.read(db, "shared")[0]

    def test_model_failure_persists_no_award_then_explicit_retry(self):
        self.planner.request.side_effect = Unavailable("invalid_response")
        self.assertTrue(self.store.tick(self.planner))
        r = self.state().requests[self.r.id]
        self.assertEqual(r.state, "blocked")
        self.assertFalse(r.result)
        self.assertFalse(self.store.tick(self.planner))
        with self.store.transaction() as db:
            s, _ = self.store.read(db, "shared")
            intake.enqueue(s, s.requests[r.id], True)
            self.store.save(db, "shared", s)
        self.planner.request.side_effect = None
        self.planner.request.return_value = Decisions(
            reviews=(
                Resolution(
                    id="N100",
                    kind="bridge",
                    units=1,
                    months=1,
                    urgent=True,
                    reason="One unit pending confirmation.",
                ),
            )
        )
        self.store.tick(self.planner)
        r = self.state().requests[r.id]
        self.assertEqual((r.state, r.reviewer, r.result.units), ("approved", "model", 1))
        self.assertNotIn(r.id, json.dumps(self.planner.request.call_args.args[1]))

    def test_model_budget_never_silently_approves(self):
        self.planner.calls = 1
        self.assertFalse(self.store.tick(self.planner))
        self.assertFalse(self.store.tick(None))
        self.planner.request.assert_not_called()
        self.assertEqual(self.state().requests[self.r.id].state, "queued")

    def test_restart_without_model_recovers_stale_review_without_sending_again(self):
        with self.store.transaction() as db:
            state, _ = self.store.read(db, "shared")
            old = intake.lease(state)
            state.requests[old.id].job_time = 1
            self.store.save(db, "shared", state)
        self.assertFalse(self.store.tick(None))
        state = self.state()
        self.assertEqual(state.requests[old.id].state, "blocked")
        result = Resolution(id="N100", kind="fund", units=1, months=1, urgent=True, reason="Late answer.")
        intake.resolve(state, old, result)
        self.assertFalse(state.requests[old.id].result)

    def test_lease_does_not_hold_the_database_open_during_a_call(self):
        def interrupt(*args):
            with self.store.transaction() as db:
                state, _ = self.store.read(db, "shared")
                intake.stop(state, "A", self.r.id)
                self.store.save(db, "shared", state)
            return Decisions(
                reviews=(
                    Resolution(id="N100", kind="fund", units=1, months=1, urgent=True, reason="Approved."),
                )
            )

        self.planner.request.side_effect = interrupt
        self.store.tick(self.planner)
        self.assertEqual(self.state().requests[self.r.id].state, "paused")


def hidden(html, action):
    for tag in re.findall(r"<form\b.*?</form>", html, re.S):
        body = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', tag))
        if body.get("action") == action:
            return body
    raise AssertionError(f"Missing form {action}")


@unittest.skipIf(TestClient is None, "Install the portal and portal-test extras for HTTP tests")
class PortalHTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "pilot.sqlite3"
        self.app = create_app(self.path, worker=False)

    def register(self, login, role):
        c = TestClient(self.app)
        response = c.post(
            "/action",
            data=hidden(c.get("/").text, "register")
            | dict(login=login, role=role, password="fictional-user-42"),
        )
        self.assertEqual(response.status_code, 200, response.text[:400])
        return c

    def live_state(self, c):
        store = self.app.state.store
        with store.transaction(False) as db:
            auth = store.session(db, c.cookies["dike_session"])
            return store.read(db, auth["room"])[0]

    def live_action(self, c, action, **args):
        data = hidden(c.get("/live").text, action) | args
        reply = c.post("/action", data=data)
        self.assertEqual(reply.status_code, 200, reply.text[:300])
        return reply.text

    def test_running_room_is_interactive_and_only_participant_can_sign_own_receipt(self):
        c = TestClient(self.app)
        self.assertIn("自动运行中", self.live_action(c, "open-run"))
        self.live_action(
            c, "live-submit", statement="No heating this week", item="warm", units=1, months=1, agree="yes"
        )
        self.live_action(c, "live-donate", item="warm", units=3, months=1, agree="yes")
        s = self.live_state(c)
        self.assertEqual(len(s.requests), 4)
        self.assertFalse(s.deliveries)
        store = self.app.state.store
        store.run_private(s.live.next_tick)
        store.run_private(self.live_state(c).live.next_tick)
        s = self.live_state(c)
        mine = next(r for r in s.requests.values() if r.id not in s.live.actors)
        self.assertTrue(s.pending(mine))
        self.assertEqual(mine.reviewer, "practice")
        other = next(iter(s.live.actors))
        self.assertEqual(s.requests[other].reviewer, "chatgpt")
        self.assertIn("当时可用的核对材料", c.get("/manage/practice?id=" + other).text)
        data = hidden(c.get("/live").text, "live-receive") | dict(agree="yes")
        self.assertEqual(c.post("/action", data=data | dict(id=other)).status_code, 403)
        self.assertIn("回执已送达捐赠人", c.post("/action", data=data).text)
        self.assertEqual(c.post("/action", data=data).status_code, 409)
        s = self.live_state(c)
        self.assertEqual(s.status(s.requests[mine.id]), "received")
        with store.transaction(False) as db:
            self.assertFalse(store.read(db, "shared")[0].requests)

    def test_village_events_match_the_journal_and_only_link_to_read_only_views(self):
        c = TestClient(self.app)
        self.live_action(c, "open-run")
        self.live_action(c, "run", op="pause")
        self.live_action(c, "run", op="review")
        self.live_action(c, "live-donate", item="food", units=2, months=1, agree="yes")
        page = self.live_action(c, "run", op="once")
        self.assertIn('id="village"', page)
        s = self.live_state(c)
        rows = re.findall(
            r'data-seq="(\d+)" data-kind="(\w+)" data-case="([^"]*)" data-family="[^"]*" data-href="([^"]*)"',
            page,
        )
        self.assertTrue(
            {"submitted", "decision", "deposit", "allocate", "receive"} <= {row[1] for row in rows}
        )
        before = c.get("/status").json()
        for seq, kind, case, url in rows:
            e = s.journal[int(seq) - 1]
            self.assertEqual((e.kind, e.case), (kind, case))
            self.assertTrue(url.startswith("/manage/practice?"))
            if kind == "allocate":
                self.assertIn("view=rounds&amp;id=" + str(e.data["queue"]), url)
            self.assertEqual(c.get(url.replace("&amp;", "&")).status_code, 200)
        self.assertEqual(c.get("/status").json(), before)

    def test_live_model_requires_consent_and_never_uses_practice_for_model_jobs(self):
        planner = Mock(stopped=False, calls=0)
        planner.settings.max_calls = 3
        self.app = create_app(self.path, planner, worker=False, live_reviews=True)
        c = TestClient(self.app)
        self.live_action(c, "open-run")
        self.live_action(c, "run", op="pause")
        data = hidden(c.get("/live").text, "live-submit") | dict(
            statement="I need warm clothes.", item="warm", units=3, months=2, agree="yes"
        )
        self.assertEqual(c.post("/action", data=data).status_code, 400)
        self.assertEqual(c.post("/action", data=data | dict(model_ok="yes")).status_code, 200)
        self.live_action(c, "run", op="review")
        store = self.app.state.store
        self.assertFalse(store.tick(planner, True))
        self.live_action(c, "run", op="start")
        self.assertFalse(store.tick(planner))
        planner.request.assert_not_called()
        s = self.live_state(c)
        own = next(r for r in s.requests.values() if r.id not in s.live.actors)
        self.assertEqual(own.state, "queued")
        planner.request.return_value = Decisions(
            reviews=(
                Resolution(
                    id="N100",
                    kind="bridge",
                    units=1,
                    months=1,
                    urgent=True,
                    reason="One parcel pending clarification.",
                ),
            )
        )
        self.assertTrue(store.tick(planner, True))
        self.assertEqual(planner.request.call_args.args[1]["applications"][0]["S"], data["statement"])
        self.assertFalse(store.tick(planner, True))
        planner.request.assert_called_once()
        result = self.live_state(c).requests[own.id]
        self.assertEqual((result.reviewer, result.result.units), ("model", 1))
        self.assertIn("One parcel pending clarification.", c.get("/live").text)
        self.live_action(
            c,
            "live-submit",
            statement="I need food too.",
            item="food",
            units=1,
            months=1,
            agree="yes",
            model_ok="yes",
        )
        planner.request.side_effect = Unavailable("offline")
        self.assertTrue(store.tick(planner, True))
        self.live_action(c, "run", op="review")
        self.assertEqual(next(reversed(self.live_state(c).requests.values())).state, "blocked")

    def test_independent_clock_pause_supply_shock_restart_and_cleanup(self):
        c = TestClient(self.app)
        self.live_action(c, "open-run")
        self.live_action(c, "run", op="settings", interval=2, gifts="yes", households="yes")
        self.live_action(c, "run", op="stop-gifts")
        store = Database(self.path)
        now = self.live_state(c).live.next_tick
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(store.run_private, [now, now]))
        self.assertEqual(self.live_state(c).live.cycles, 1)
        store.run_private(now + 2)
        store.run_private(now + 4)
        self.assertEqual(len(self.live_state(c).requests), 4)
        self.assertFalse(self.live_state(c).gifts)
        self.live_action(c, "run", op="pause")
        store.run_private(now + 30)
        self.assertEqual(self.live_state(c).live.cycles, 3)
        self.live_action(c, "run", op="resume-gifts")
        self.live_action(c, "run", op="once")
        self.assertTrue(self.live_state(c).gifts)
        self.live_action(c, "run", op="start")
        c.post("/action", data=hidden(c.get("/account").text, "logout"))
        with store.transaction(False) as db:
            self.assertFalse(db.execute("SELECT room FROM clocks").fetchall())
        registered = self.register("registered", "donor")
        for action in ("run", "open-run", "live-submit", "live-donate", "live-receive"):
            data = hidden(registered.get("/account").text, "logout") | dict(action=action, op="start")
            self.assertEqual(registered.post("/action", data=data).status_code, 403)

    def submit(self, c, units=2, **extra):
        data = (
            hidden(c.get("/new").text, "submit")
            | dict(
                item="food",
                statement="Private <script>alert(1)</script>",
                units=units,
                months="2",
                agree="yes",
            )
            | extra
        )
        return c.post("/action", data=data)

    def donate(self, c, units=1):
        data = hidden(c.get("/give").text, "donate") | dict(item="food", units=units, months=1, agree="yes")
        return c.post("/action", data=data)

    def test_real_sessions_do_not_share_access_and_state_survives_restart(self):
        a = self.register("owner", "applicant")
        d = self.register("donor", "donor")
        other = self.register("neighbor", "applicant")
        r = self.submit(a, 1, listed="yes")
        case = r.url.path
        self.assertIn("等待物资", r.text)
        self.assertNotIn("<script>alert", r.text)
        self.assertIn("&lt;script&gt;", r.text)
        self.assertIn(case.split("/")[-1], d.get("/give").text)
        self.assertNotIn("Private", d.get("/give").text)
        self.assertEqual(other.get(case).status_code, 403)
        self.assertEqual(d.get(case).status_code, 403)
        self.assertEqual(a.get("/give").status_code, 403)
        self.assertEqual(d.get("/new").status_code, 403)
        self.assertIn("已分配", self.donate(d).text)
        receive = hidden(a.get(case).text, "receive") | {"agree": "yes"}
        attack = receive | hidden(other.get("/account").text, "logout") | {"action": "receive"}
        self.assertEqual(other.post("/action", data=attack).status_code, 403)
        self.assertIn("本期已签收", a.post("/action", data=receive).text)
        self.assertIn("已签收", d.get("/inbox").text)
        self.assertEqual(a.post("/action", data=receive).status_code, 409)
        old = a.cookies.get("dike_session")
        a.post("/action", data=hidden(a.get("/account").text, "logout"))
        after = TestClient(create_app(self.path, worker=False))
        after.cookies.set("dike_session", old)
        self.assertNotIn("Private", after.get(case).text)
        after.cookies.clear()
        signin = hidden(after.get("/").text, "login") | dict(login="owner", password="fictional-user-42")
        self.assertIn("本期已签收", after.post("/action", data=signin).text)
        self.assertNotIn(b"fictional-user-42", self.path.read_bytes())

    def manager(self):
        c = TestClient(self.app)
        login = c.get("/manage")
        form = hidden(login.text, "manager-login")
        key = self.app.state.store.manager_file
        self.assertFalse(key.stat().st_mode & 0o077)
        secret = key.read_text().strip()
        self.assertNotIn(secret, login.text)
        self.assertEqual(c.get("/assets/" + key.name).status_code, 404)
        self.assertEqual(c.post("/action", data=form | dict(access="wrong")).status_code, 401)
        response = c.post("/action", data=form | dict(access=secret))
        self.assertEqual(response.status_code, 200)
        self.assertIn("分配工作台", response.text)
        self.assertNotIn(secret, response.text)
        self.assertNotIn(secret.encode(), self.path.read_bytes())
        return c

    def test_shared_manager_is_a_read_only_observer_not_a_member(self):
        a = self.register("owner", "applicant")
        d = self.register("maker", "donor")
        request = self.submit(a)
        self.donate(d)
        path = request.url.path
        key = path.split("/")[-1]
        c = self.manager()
        desk_page = c.get("/manage?id=" + key)
        self.assertIn("Private &lt;script&gt;", desk_page.text)
        self.assertNotIn("<script>alert", desk_page.text)
        self.assertNotIn("maker", desk_page.text)
        self.assertIn("分配前的候选队列", c.get("/manage?view=rounds").text)
        self.assertIn("逐笔平衡", c.get("/manage?view=stock").text)
        self.assertEqual(c.get(path).status_code, 403)
        self.assertEqual(c.get("/manage/practice").status_code, 403)
        self.assertNotIn("Private", d.get("/manage?id=" + key).text)
        self.assertNotIn(key, d.get("/manage?view=history").text)
        self.assertNotIn("Private", c.get("/manage/cases").text)
        self.assertEqual(d.get("/manage/practice").status_code, 403)
        old_status = c.get("/status").json()
        sign = hidden(a.get(path).text, "receive") | dict(agree="yes")
        forged = sign | hidden(desk_page.text, "logout") | dict(action="receive")
        self.assertEqual(c.post("/action", data=forged).status_code, 403)
        self.assertEqual(c.get("/status").json(), old_status)
        a.post("/action", data=sign)
        self.assertGreater(c.get("/status").json()["version"], old_status["version"])
        self.assertIn("确认签收", c.get("/manage?view=history").text)
        with self.app.state.store.transaction(False) as db:
            state, _ = self.app.state.store.read(db, "shared")
            self.assertEqual(set(state.members.values()), {"applicant", "donor"})
            self.assertNotIn(old_status["member"], state.members)
        fresh = TestClient(create_app(self.path, worker=False))
        fresh.cookies.update(c.cookies)
        self.assertIn("确认签收", fresh.get("/manage?view=history").text)
        fresh.post("/action", data=hidden(fresh.get("/manage").text, "logout"))
        self.assertNotIn("Private", c.get("/manage?id=" + key).text)

    def test_drafts_and_handover_codes_are_excluded_until_consent(self):
        h = self.register("helper", "helper")
        c = self.manager()
        draft = self.submit(h)
        code = re.search(r'id="handover-value">([A-Z0-9]+)', draft.text)[1]
        for view in ("cases", "history"):
            html = c.get("/manage?view=" + view).text
            self.assertNotIn("Private", html)
            self.assertNotIn(code, html)
        a = self.register("recipient", "applicant")
        inspect = hidden(a.get("/handover").text, "inspect") | dict(code=code)
        confirm = hidden(a.post("/action", data=inspect).text, "accept")
        a.post("/action", data=confirm | dict(agree="yes"))
        self.assertIn("Private", c.get("/manage").text)
        self.assertNotIn(code, c.get("/manage").text)

    def test_lab_never_calls_the_provider_or_changes_shared_state(self):
        planner = Mock(stopped=False, calls=0)
        planner.settings.max_calls = 6
        self.app = create_app(self.path, planner, worker=False)
        a = self.register("member", "applicant")
        version = a.get("/status").json()
        for view, label in [
            ("cases", "ChatGPT"),
            ("rounds", "分配前的候选队列"),
            ("stock", "逐笔平衡"),
            ("history", "回访结果"),
        ]:
            result = a.get("/manage/cases?view=" + view + "&step=12&share=75")
            self.assertEqual(result.status_code, 200)
            self.assertIn(label, result.text)
            self.assertIn("C02", result.text)
        for query in ("step=0", "units=200&item=warm", "step=19", "share=105", "share=22", "item=bitcoin"):
            self.assertEqual(a.get("/manage/cases?" + query).status_code, 400)
        self.assertEqual(a.get("/manage/cases?step=1&id=C14").status_code, 404)
        self.assertEqual(a.get("/status").json(), version)
        with self.app.state.store.transaction(False) as db:
            s, _ = self.app.state.store.read(db, "shared")
            self.assertFalse(s.requests or s.deposits or s.journal)
        planner.request.assert_not_called()

    def test_manager_cannot_be_self_registered_and_practice_is_isolated(self):
        c = TestClient(self.app)
        start = c.get("/").text
        for role in ("manager", "@read-only"):
            form = hidden(start, "register") | dict(role=role, login="fake", password="fictitious")
            self.assertEqual(c.post("/action", data=form).status_code, 400)
        self.assertEqual(c.get("/manage/practice").status_code, 403)
        c.post("/action", data=hidden(start, "demo"))
        self.submit(c)
        self.assertIn("Private", c.get("/manage/practice").text)
        self.assertNotIn("Private", c.get("/manage").text)
        self.assertNotIn("Private", self.manager().get("/manage").text)
        other = TestClient(self.app)
        other.post("/action", data=hidden(other.get("/").text, "demo"))
        self.assertNotIn("Private", other.get("/manage/practice").text)

    def test_stale_receipt_cannot_sign_new_allocations(self):
        a = self.register("owner", "applicant")
        d = self.register("donor", "donor")
        r = self.submit(a)
        self.donate(d)
        old = hidden(a.get(r.url.path).text, "receive") | {"agree": "yes"}
        self.donate(d)
        self.assertEqual(a.post("/action", data=old).status_code, 409)
        self.assertNotIn("已签收", d.get("/inbox").text)
        fresh = hidden(a.get(r.url.path).text, "receive") | {"agree": "yes"}
        self.assertIn("本期已签收", a.post("/action", data=fresh).text)

    def test_consent_for_provider_and_clarification_journey_through_http(self):
        planner = Mock(stopped=False, calls=0)
        planner.settings.max_calls = 2
        self.app = create_app(self.path, planner, worker=False)
        a = self.register("owner", "applicant")
        d = self.register("donor", "donor")
        self.donate(d)
        self.assertEqual(self.submit(a).status_code, 400)
        self.assertEqual(self.submit(a, model_ok="yes", review_mode="practice").status_code, 409)
        form = self.submit(a, model_ok="yes")
        self.assertIn("等待模型评审", form.text)
        case = form.url.path
        planner.request.return_value = Decisions(
            reviews=(
                Resolution(
                    id="N100",
                    kind="check",
                    units=0,
                    months=0,
                    urgent=False,
                    reason="Need confirmation of supply dates.",
                ),
            )
        )
        self.app.state.store.tick(planner)
        html = a.get(case).text
        self.assertIn("请补充说明", html)
        self.assertIn("confirmation of supply dates", html)
        self.assertNotIn("已分配", d.get("/inbox").text)
        update = hidden(a.get(case.replace("/case/", "/update/")).text, "change")
        data = dict(
            agree="yes",
            model_ok="yes",
            statement="New statement.",
            evidence="Food lasts until Friday.",
            units=2,
            months=2,
        )
        self.assertIn("等待模型评审", a.post("/action", data=update | data).text)
        planner.request.return_value = Decisions(
            reviews=(
                Resolution(
                    id="N100", kind="bridge", units=1, months=1, urgent=True, reason="Bridge for one parcel."
                ),
            )
        )
        self.app.state.store.tick(planner)
        self.assertIn("Bridge for one parcel", a.get(case).text)
        self.assertIn("待签收", a.get(case).text)
        self.assertNotIn("Friday", d.get("/inbox").text)
        self.assertEqual(planner.request.call_count, 2)
        private = TestClient(self.app)
        private.post("/action", data=hidden(private.get("/").text, "demo"))
        self.assertIn("模拟核准", self.submit(private).text)
        self.assertFalse(self.app.state.store.tick(planner))
        self.assertEqual(planner.request.call_count, 2)

    def test_demo_isolation_session_rotation_and_no_role_switch_in_shared_room(self):
        a = self.register("real", "applicant")
        d = TestClient(self.app)
        html = d.post("/action", data=hidden(d.get("/").text, "demo")).text
        self.assertIn("进入下月", html)
        case = self.submit(d).url.path
        self.assertEqual(a.get(case).status_code, 403)
        self.assertNotIn(case, a.get("/").text)
        switch = hidden(d.get("/").text, "switch") | {"role": "donor"}
        fake = switch | hidden(a.get("/account").text, "logout") | {"action": "switch"}
        self.assertEqual(a.post("/action", data=fake).status_code, 403)
        self.assertIn("发起捐赠", d.post("/action", data=switch).text)
        self.assertEqual(d.post("/action", data=switch).status_code, 403)
        self.assertEqual(d.get(case).status_code, 403)
        self.assertEqual(d.get("/assets/llm.local.toml").status_code, 404)
        d.post("/action", data=hidden(d.get("/account").text, "logout"))
        with self.app.state.store.transaction(False) as db:
            self.assertEqual([x[0] for x in db.execute("SELECT room FROM spaces")], ["shared"])
        self.assertEqual(d.get("/status").headers["x-dike-portal"], "1")

    def test_bad_origin_missing_token_and_duplicate_spend_are_rejected(self):
        d = self.register("donor", "donor")
        post = hidden(d.get("/give").text, "donate") | dict(item="cash", units=7, months=1, agree="yes")
        self.assertEqual(
            d.post("/action", data=post, headers={"Origin": "https://invalid.example"}).status_code, 403
        )
        self.assertEqual(d.post("/action", data=post | {"csrf": "wrong"}).status_code, 403)
        self.assertEqual(d.post("/action", data=post | {"units": -1}).status_code, 400)
        self.assertEqual(d.post("/action", data=post | {"units": 0}).status_code, 400)

        def send(_):
            with TestClient(self.app) as visitor:
                visitor.cookies.update(d.cookies)
                return visitor.post("/action", data=post).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(send, range(2))), [200, 409])
        store = self.app.state.store
        with store.transaction(False) as db:
            s, _ = store.read(db, "shared")
            self.assertEqual(sum(d.left for d in s.deposits.values()), 7)
