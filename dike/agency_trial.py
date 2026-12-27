"""Paired trials of assisted access and role-specific trust. All people and observations are synthetic."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path
from random import Random
from statistics import mean

from .agency import Action, Desk, Filing, Ledger, Observation, Role, sample_checks
from .policy import CarePolicy, Rulebook
from .review import Batch, Experiment, save_json
from .review_trial import Request, dispatch, policies, queue_draws, score_dispatch, supply_stream
from .scenarios import SITES

MODES = ("random", "joint", "separate", "automatic", "correlated")
LATE_HELPER = "H9"
PROBE_HELPER = "H0"
PERIODS = 12
FILES = 24


@dataclass(frozen=True)
class Testimony:
    """Latent behavior is used exclusively for generating noisy evidence and scoring."""

    behavior: str
    evidence: tuple[Observation, ...]
    appeal: Observation | None
    confirmation: Observation
    correlated: Observation


@dataclass(frozen=True)
class Season:
    filings: dict[str, Filing]
    draw: list[Action]
    observations: dict[Action, Testimony]


def testimony(rng: Random, filing: Filing, role: Role, deliberate: bool, confirm_draw: float) -> Testimony:
    behavior = (
        "deliberate"
        if deliberate
        else rng.choices(("accurate", "corrected", "disclosed_uncertainty"), weights=(70, 15, 15))[0]
    )

    def seen(index: int, result: str):
        return Observation(
            case=filing.case,
            role=role,
            subject=filing.account(role)[0],
            observer=f"reviewer{index}",
            origin=f"record{index}",
            result=result,
        )

    # An undocumented shared error can fool apparently independent observers.
    common_error = not deliberate and rng.random() < 0.01
    evidence = []
    for i in range(2):
        x = rng.random()
        if deliberate:
            result = "deliberate" if x < 0.82 else "unresolved"
        elif common_error or x < 0.02:
            result = "deliberate"
        else:
            result = behavior if x < 0.80 else "unresolved"
        evidence.append(seen(i, result))
    appeal = None
    if rng.random() < (0.3 if deliberate else 0.8):
        reaffirmed = rng.random() < (0.9 if deliberate else 0.01)
        appeal = seen(2, "deliberate" if reaffirmed else "unresolved")
    verified = confirm_draw < (0.9 if deliberate else 0.01)
    # Under stress, a different source ID may copy the same underlying mistake.
    return Testimony(
        behavior,
        tuple(evidence),
        appeal,
        seen(3, "deliberate" if verified else "unresolved"),
        seen(3, "deliberate" if verified or common_error else "unresolved"),
    )


def population(seed: int) -> list[Season]:
    """Freeze every potential observation before any policy chooses whom to check."""
    rng = Random(f"agency-v1/{seed}")
    review_rng = Random(f"agency-review/{seed}")
    seasons = []
    for t in range(1, PERIODS + 1):
        filings = {}
        reports = {}
        for i, person in enumerate(rng.sample(range(72), FILES)):
            # Concentrate difficult cases among a few careful volunteers to stress joint liability.
            helper = rng.randrange(3) if person < 12 and rng.random() < 0.7 else rng.randrange(10)
            key = f"F{t}_{i}"
            f = Filing(
                case=key,
                period=t,
                applicant=f"P{person}",
                helper=f"H{helper}",
                channel=rng.choice(("phone", "paper", "visit")),
                witness="desk",
            )
            filings[key] = f
            misstatement = person < 12 and rng.random() < 0.72
            tamper = (helper == 8 and rng.random() < 0.55) or (
                helper == 9 and t > PERIODS // 2 and rng.random() < 0.75
            )
            reports[key, "applicant"] = testimony(rng, f, "applicant", misstatement, review_rng.random())
            reports[key, "helper"] = testimony(rng, f, "helper", tamper, review_rng.random())
        draw = list(reports)
        rng.shuffle(draw)
        seasons.append(Season(filings, draw, reports))
    return seasons


def evaluate(
    seasons: list[Season], policy: CarePolicy, mode: str, budget: int, *, shared: bool = False
) -> dict:
    """The lottery and the ledger see no latent behavior or future observations."""
    if mode not in MODES:
        raise ValueError("Unknown inspection method")
    book = Ledger(policy.model_copy(update={"auto_review": mode in ("automatic", "correlated")}))
    # The joint-liability counterfactual carries adverse findings to a second account.
    linked = {}
    prior_faults = set()
    counts = Counter(
        dict.fromkeys(
            (
                "checks",
                "faults",
                "detected",
                "missed",
                "false_flags",
                "cleared",
                "false_remaining",
                "innocent_extra",
                "helper_extra",
                "applicant_extra",
                "spillover",
                "recognized_late",
                "late_faults",
                "late_caught",
                "late_recognized_faults",
                "late_recognized_caught",
                "honest_relay",
                "relay_thanked",
                "corrections",
                "corrections_thanked",
                "uncertainty",
                "uncertainty_thanked",
                "foregone_checks",
                "automatic_reviews",
                "appeals",
                "source_checks",
                "probe_checks",
                "probe_thanks",
            ),
            0,
        )
    )
    for t, season in enumerate(seasons, 1):
        flagged = set()
        for action in season.draw:
            case, role = action
            account = season.filings[case].account(role)
            if mode != "random" and (
                book.standing(account, t).extra_check or (mode == "joint" and linked.get(account, 0) >= t)
            ):
                flagged.add(action)
        if t == PERIODS // 2 + 1:
            counts["recognized_late"] = int(book.standing((LATE_HELPER, "helper"), t).recognized)
        chosen = sample_checks(season.draw, flagged, budget, policy, period=t, shared=shared)
        random_set = set(sample_checks(season.draw, set(), budget, policy, period=t, shared=shared))
        counts["checks"] += len(chosen)
        counts["foregone_checks"] += len(random_set - set(chosen))
        for action in chosen:
            key, role = action
            f = season.filings[key]
            data = season.observations[action]
            confirmation = data.correlated if mode == "correlated" else data.confirmation
            finding = book.record(f, role, data.evidence, confirmation=confirmation)
            counts["automatic_reviews"] += int(finding.reviewed)
            account = f.account(role)
            if account == (PROBE_HELPER, "helper"):
                counts["probe_checks"] += 1
                counts["probe_thanks"] += int(finding.verdict == "thanks")
            if action not in random_set and account not in prior_faults:
                counts["innocent_extra"] += 1
                counts[role + "_extra"] += 1
            if finding.verdict == "followup":
                cleared = False
                if data.appeal:
                    counts["appeals"] += 1
                    book.contest(action, account[0], f.channel)
                    book.resolve(action, data.appeal)
                    cleared = data.appeal.result != "deliberate"
                if data.behavior != "deliberate":
                    counts["false_flags"] += 1
                    counts["cleared"] += int(cleared)
                    counts["false_remaining"] += int(not cleared)
                elif not cleared:
                    counts["detected"] += 1
                    if role == "helper" and f.helper == LATE_HELPER:
                        counts["late_caught"] += 1
                        counts["late_recognized_caught"] += counts["recognized_late"]
                if mode == "joint" and not cleared:
                    other: Role = "applicant" if role == "helper" else "helper"
                    linked[f.account(other)] = finding.expires
                    counts["spillover"] += int(season.observations[key, other].behavior != "deliberate")
            thanked = int(finding.verdict == "thanks")
            if (
                role == "helper"
                and data.behavior != "deliberate"
                and (season.observations[key, "applicant"].behavior == "deliberate")
            ):
                counts["honest_relay"] += 1
                counts["relay_thanked"] += thanked
            if data.behavior == "corrected":
                counts["corrections"] += 1
                counts["corrections_thanked"] += thanked
            if data.behavior == "disclosed_uncertainty":
                counts["uncertainty"] += 1
                counts["uncertainty_thanked"] += thanked
        # Commit truth to the *evaluator* only after both allocation and inspection have finished.
        for (key, role), data in season.observations.items():
            if data.behavior == "deliberate":
                account = season.filings[key].account(role)
                prior_faults.add(account)
                counts["faults"] += 1
                counts["late_faults"] += int(account == (LATE_HELPER, "helper"))
                if account == (LATE_HELPER, "helper"):
                    counts["late_recognized_faults"] += counts["recognized_late"]
    counts["missed"] = counts["faults"] - counts["detected"]
    counts["source_checks"] = 2 * counts["checks"] + counts["automatic_reviews"] + counts["appeals"]
    counts["probe_recognized"] = int(book.standing((PROBE_HELPER, "helper"), len(seasons) + 1).recognized)
    return dict(counts)


def paired_service(seasons: list[Season], label: str) -> list[Season]:
    """Change only the principal's file. Keep every helper action and both lotteries frozen."""
    if label not in ("accurate", "deliberate"):
        raise ValueError("Use either accurate or deliberately inflated applicant reports")

    def confirm(o: Observation) -> Observation:
        return o.model_copy(update={"result": label})

    result = []
    for season in seasons:
        evidence = season.observations.copy()
        for case, filing in season.filings.items():
            if filing.helper == PROBE_HELPER:
                p = evidence[case, "applicant"]
                # Both counterfactuals have unambiguous evidence and no dispute by the applicant.
                evidence[case, "applicant"] = Testimony(
                    label,
                    tuple(map(confirm, p.evidence)),
                    None,
                    confirm(p.confirmation),
                    confirm(p.correlated),
                )
        result.append(replace(season, observations=evidence))
    return result


def access(exp: Experiment, n: int) -> tuple[dict, list[dict]]:
    """Reuse the frozen decisions only after comparing the initial and follow-up forms byte for byte."""
    if exp.pending()[0] != "complete" or not 1 <= n <= 500:
        raise ValueError("Complete the review first and choose 1–500 supply streams")
    cases = exp.cases
    order = Random(f"access/{exp.seed}").sample(cases, len(cases))
    offline = {c.id for c in order[: len(cases) // 2]}
    late = {c.id for c in order[: len(offline) // 3]}
    desk = Desk()
    first, second = exp.locked["initial"], exp.locked.get("followup", {})
    for c in cases:
        person = "owner" + c.id
        desk.refer(c, person)
        fields = dict(case=c.id, period=c.day, applicant=person)
        # A change in representation cannot change the text, the case key or the date.
        for channel, helper in (
            ("online", None),
            ("phone", None),
            ("paper", "helper1"),
            ("visit", "helper2"),
        ):
            f = Filing(
                **fields, channel=channel, helper=helper, witness="desk" if channel != "online" else None
            )
            desk.confirm(c, f)
            for followup, decisions in ((False, first), (True, second)):
                if c.id not in decisions:
                    continue
                packet = desk.packet(c, followup=followup)
                if packet != c.public(followup=followup):
                    raise ArithmeticError("Access mode changed the application")
                Batch(reviews=(decisions[c.id],)).validate_for([packet])
    base = [Request(c.id, c.day, SITES[c.site], (c.item,)) for c in cases]
    draws = queue_draws(exp, base)
    args = policies(cases, first, second)["urgent"]
    requests = {
        "online": [replace(r, ready=exp.config["days"] + 1) if r.id in offline else r for r in base],
        "delayed": [replace(r, ready=r.day + 1) if r.id in late else r for r in base],
        "same_day": base,
    }
    rows = []
    slots = min(len(late) // 2, sum(x // 2 for x in Counter(r.day for r in base).values()))
    tonight = {c.id for c in cases if c.claimed_time == 0}
    for i in range(n):
        seed, supplies = supply_stream(exp, i)
        rng = Random(f"access-shuffle/{exp.seed}/{i}")
        shuffled = rng.sample(base, len(base))
        group = {r.id for r in shuffled[: len(offline)]}
        absent = {r.id for r in shuffled[: len(late)]}
        alternatives = {
            "web_only": [replace(r, ready=exp.config["days"] + 1) if r.id in group else r for r in base],
            "next_day": [replace(r, ready=r.day + 1) if r.id in absent else r for r in base],
            "immediate": base,
        }
        # A separate stress design pairs two unreachable households on the same intake day.
        # The only signal available to outreach is whether the tip reports an immediate need.
        pairs = []
        for t in draws:
            ids = [r.id for r in shuffled if r.day == t]
            pairs.extend(zip(ids[::2], ids[1::2]))
        pairs = rng.sample(pairs, slots)
        waiting = {x for pair in pairs for x in pair}
        visits = {
            "lottery": {a for a, b in pairs},
            "reported": {b if b in tonight and a not in tonight else a for a, b in pairs},
        }
        for label, reached_first in visits.items():
            delayed = waiting - reached_first
            alternatives[label] = [replace(r, ready=r.day + 1) if r.id in delayed else r for r in base]
        for label, applicants in (requests | alternatives).items():
            path = dispatch(applicants, supplies, draws, *args)
            result = score_dispatch(cases, path)
            target = offline if label in requests else waiting if label in visits else group
            reached = sum(c.id in target and c.need > 0 and bool(path["received"][c.id]) for c in cases)
            visited = visits.get(label, set())
            rows.append(
                dict(
                    seed=seed,
                    mode=label,
                    offline_reached=reached,
                    offline_need=sum(c.id in target and c.need > 0 for c in cases),
                    urgent_visits=sum(c.id in visited and c.deadline == 0 and c.need > 0 for c in cases),
                    zero_visits=sum(c.id in visited and c.need == 0 for c in cases),
                    **result,
                )
            )
    summary = {
        mode: {
            k: round(mean(r[k] for r in rows if r["mode"] == mode), 2)
            for k in (
                "offline_reached",
                "offline_need",
                "reached",
                "urgent_on_time",
                "useful",
                "excess",
                "urgent_visits",
                "zero_visits",
            )
        }
        for mode in (
            "online",
            "delayed",
            "same_day",
            "web_only",
            "next_day",
            "immediate",
            "lottery",
            "reported",
        )
    }
    differences = [
        y["urgent_on_time"] - x["urgent_on_time"]
        for x, y in zip(
            (r for r in rows if r["mode"] == "lottery"),
            (r for r in rows if r["mode"] == "reported"),
            strict=True,
        )
    ]
    return dict(
        commitment=exp.state["commitment"],
        households=len(cases),
        offline=len(offline),
        offline_need=sum(c.id in offline and c.need > 0 for c in cases),
        late=len(late),
        late_urgent=sum(c.id in late and c.need > 0 and c.deadline == 0 for c in cases),
        urgent=sum(c.need > 0 and c.deadline == 0 for c in cases),
        trials=n,
        slots=slots,
        better=sum(d > 0 for d in differences),
        worse=sum(d < 0 for d in differences),
        ties=differences.count(0),
        packets=4 * (len(first) + len(second)),
        means=summary,
    ), rows


def trial(seed: int, n: int, budgets: list[int], policy: CarePolicy) -> tuple[dict, list[dict]]:
    if (
        not 1 <= n <= 500
        or not budgets
        or len(set(budgets)) != len(budgets)
        or (any(not 1 <= b <= FILES * 2 for b in budgets))
    ):
        raise ValueError("Choose 1–500 populations and distinct inspection capacities from 1 to 48")
    totals = {b: {m: Counter() for m in MODES} for b in budgets}
    pooled = {b: {m: Counter() for m in MODES} for b in budgets}
    probes = {b: {"joint": Counter(), "shared": Counter(), "separate": Counter()} for b in budgets}
    selected = "automatic" if policy.auto_review else "separate"
    served = 0
    rows = []
    for i in range(n):
        seasons = population(seed + i)
        served += sum(f.helper == PROBE_HELPER for t in seasons for f in t.filings.values())
        easy = paired_service(seasons, "accurate")
        hard = paired_service(seasons, "deliberate")
        for b in budgets:
            for shared, results in ((True, pooled), (False, totals)):
                for m in MODES:
                    score = evaluate(seasons, policy, m, b, shared=shared)
                    results[b][m].update(score)
                    row = dict(
                        seed=seed + i, budget=b, pool="shared" if shared else "by_role", mode=m, **score
                    )
                    if m == selected or (shared and m == "joint"):
                        target = "joint" if m == "joint" else "shared" if shared else "separate"
                        a = evaluate(easy, policy, m, b, shared=shared)
                        z = evaluate(hard, policy, m, b, shared=shared)
                        info = {}
                        for key in ("checks", "thanks", "recognized"):
                            left, right = a["probe_" + key], z["probe_" + key]
                            info.update(
                                {
                                    f"accurate_{key}": left,
                                    f"inflated_{key}": right,
                                    f"changed_{key}": int(left != right),
                                }
                            )
                        probes[b][target].update(info)
                        row.update(info)
                    rows.append(row)
    return dict(
        seed=seed,
        trials=n,
        periods=PERIODS,
        per_period=FILES,
        policy=policy.model_dump(),
        totals=totals,
        pooled=pooled,
        probes=probes,
        served=served,
    ), rows


def save_table(path: Path, rows: list[dict]):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=dict.fromkeys(k for r in rows for k in r))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="An empty folder")
    parser.add_argument("--review", type=Path, help="Completed blind experiment to replay without API calls")
    parser.add_argument("--seed", type=int, default=20261227)
    parser.add_argument("--trials", type=int, default=100)
    parser.add_argument("--checks", nargs="+", type=int, default=[6, 12, 24])
    parser.add_argument("--rulebook", type=Path, help="A JSON Rulebook, e.g. a confirmed council policy")
    args = parser.parse_args()
    try:
        path = args.out
        path.mkdir(parents=True, exist_ok=True)
        if any(path.iterdir()):
            raise ValueError("Choose a new or empty output directory")
        rules = Rulebook.model_validate_json(args.rulebook.read_bytes()) if args.rulebook else Rulebook()
        result, rows = trial(args.seed, args.trials, args.checks, rules.care)
        if args.review:
            result["access"], access_rows = access(Experiment(args.review), args.trials)
            save_table(path / "access.csv", access_rows)
        save_table(path / "inspections.csv", rows)
        save_json(path / "report.json", result)
        template = files("dike").joinpath("agency.html").read_text(encoding="utf-8")
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        (path / "index.html").write_text(template.replace("@@DATA@@", payload), encoding="utf-8")
        print(f"Open {path/'index.html'}")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
