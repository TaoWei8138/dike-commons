"""Run, compare and replay community aid policies with deterministic inputs."""

import argparse
from pathlib import Path

from . import __version__
from .export import export, export_llm
from .llm import Planner
from .policy import Priorities, Rulebook
from .scenarios import SCENARIOS, ExtraGift, RunConfig
from .series import run_series


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version="Dike Commons " + __version__)
    cli.add_argument(
        "--llm", type=Path, metavar="CONFIG", help="Use the local API settings for one synthetic simulation"
    )
    cli.add_argument(
        "--priority-gap",
        type=int,
        default=0,
        help="Maximum score loss per replacement in LLM mode (0–100, default 0)",
    )
    cli.add_argument("--scenario", choices=[*SCENARIOS, "all"], default="winter")
    cli.add_argument("--days", type=int, default=30, help="Days to simulate (1–90)")
    cli.add_argument("--seed", type=int, default=20261226, help="First random seed (0–2147483647)")
    cli.add_argument("--cash-pct", type=int, default=100, help="Scale regular cash donations (0–200)")
    cli.add_argument("--goods-pct", type=int, default=100, help="Scale regular in-kind donations (0–200)")
    cli.add_argument("--no-buy", action="store_true", help="Disable purchases")
    cli.add_argument(
        "--flexible", action="store_true", help="Allow any outstanding item on the verified list"
    )
    cli.add_argument(
        "--add",
        action="append",
        nargs=3,
        metavar=("DAY", "TYPE", "AMOUNT"),
        default=[],
        help="Add Cash, Food, Water, Medicine or Clothing. Repeat for multiple gifts.",
    )
    cli.add_argument(
        "--weights",
        type=int,
        nargs=4,
        metavar=("URGENCY", "WAIT", "HARDSHIP", "LOTTERY"),
        help="Hold priority weights fixed instead of replaying votes. Must sum to 100.",
    )
    cli.add_argument("--out", type=Path, help="Empty directory for an offline replay, JSON and CSV reports")
    cli.add_argument(
        "--trials", type=int, default=1, help="Paired seeds per scenario (1–1000, requires --out)"
    )
    args = cli.parse_args()
    if args.llm and (args.trials != 1 or args.scenario == "all"):
        cli.error("Use one scenario and one trial per LLM run.")
    if args.priority_gap and not args.llm:
        cli.error("--priority-gap requires --llm")
    if not 0 <= args.priority_gap <= 100:
        cli.error("Choose a priority gap from 0 to 100.")
    if args.trials != 1 and not args.out:
        cli.error("Use --out for repeated trials.")
    try:
        policy = None
        if args.weights:
            u, w, h, lottery = args.weights
            policy = Rulebook(priorities=Priorities(urgency=u, waiting=w, hardship=h, lottery=lottery))
        gifts = tuple(
            ExtraGift(day=int(day), category=kind, amount=int(amount)) for day, kind, amount in args.add
        )
        configs = list(SCENARIOS) if args.scenario == "all" else [args.scenario]
        cfg = RunConfig(
            scenario=configs[0],
            days=args.days,
            seed=args.seed,
            cash_pct=args.cash_pct,
            goods_pct=args.goods_pct,
            allow_buy=not args.no_buy,
            flexible=args.flexible,
            extras=gifts,
            policy=policy,
        )
        planner = Planner.load(args.llm) if args.llm else None
        if planner and args.out:
            page, report = export_llm(cfg, planner, args.priority_gap, args.out)
            print(f"Open {page.resolve()}")
            print_llm(report)
            return
        if args.out:
            page = export(cfg, configs, args.out, args.trials)
            print(f"Open {page.resolve()}")
            return
        for scene in configs:
            r = run_series(
                cfg.model_copy(update={"scenario": scene}), planner=planner, max_score_gap=args.priority_gap
            )
            print(f"{r['title']} · {cfg.days} days · seed {cfg.seed} · synthetic data")
            print(
                "Day  New  Cash in  Goods   Buy  Sent  Delivered  Closed  Open  Expired  Stock  Balance  Rule"
            )
            for d in r["days"]:
                print(
                    f"{d['day']:3} {len(d['new_cases']):4} {d['cash']:8} {d['goods']:6} {len(d['purchases']):5}"
                    f" {d['issued']:5} {d['received']:10} {len(d['completed']):7} {d['pending']:5}"
                    f" {len(d['expired']):8} {sum(d['stock'].values()):6} {d['closing_cash']:8}  v{d['version']}"
                )
            s = r["summary"]
            if planner:
                print_llm(r)
            print(
                f"{s['families_served']}/{s['families']} households reached, {s['completed']}/{s['cases']} cases completed, "
                f"{s['received']}/{s['requested']} units delivered, {s['expired']} expired."
            )
    except (ValueError, OSError) as err:
        cli.error(str(err))


def print_llm(report):
    stats = report["llm"]
    print(
        f"LLM requests: {stats['calls']}, accepted plans: {stats['accepted']}, "
        f"changed plans: {stats['changed']}, household replacements: {stats['replaced']}"
    )
    for day in report["days"]:
        outcome = day["allocation"]
        print(f"Day {day['day']} · {outcome['source']} · {outcome['reason']}")
    if stats["calls"] and not stats["accepted"]:
        raise SystemExit("No model plan passed. All dispatches used the rule-based reference.")


if __name__ == "__main__":
    main()
