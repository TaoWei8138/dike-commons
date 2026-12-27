"""Review monthly requests and replay donation interruptions. Run python -m dike.support --help."""

from __future__ import annotations

import argparse
import json
import secrets
from importlib.resources import files
from pathlib import Path

from pydantic import ValidationError

from .agency_trial import save_table
from .continuity import distribution, outages, paired, screen, validate_transfer
from .llm import Planner, Unavailable
from .participation import learn
from .policy import Rulebook
from .reconnect import compare_visits
from .renewal import Decisions, RenewalBook
from .review import save_json


def study(
    book: RenewalBook,
    rulebook: Rulebook,
    seed: int,
    trials: int,
    out: Path,
    validation: RenewalBook | None = None,
    outage_test: RenewalBook | None = None,
):
    if book.packet():
        raise ValueError("Complete the monthly reviews first")
    if validation and (validation.packet() or validation.seed == book.seed):
        raise ValueError("Validation requires a different, fully reviewed population")
    if outage_test and (
        validation is None or outage_test.packet() or outage_test.seed in (book.seed, validation.seed)
    ):
        raise ValueError("The moving outage test requires three separate, completed cohorts")
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise ValueError("Choose an empty directory for the replay")
    rule = rulebook.continuity
    result, rows = paired(book, rule, seed, trials)
    result["rulebook"] = rulebook.model_dump()
    save_table(out / "paths.csv", rows)
    result["learning"], learning = learn(seed, trials, rule)
    save_table(out / "learning.csv", learning)
    result["comparison"], candidates = screen(book, rule, seed, trials)
    save_table(out / "candidates.csv", candidates)
    result["shifts"] = distribution(book, rule, result["comparison"], trials)
    if validation:
        result["validation"], rows = validate_transfer(
            validation, rule, result["comparison"], seed + 20000, trials
        )
        save_table(out / "validation.csv", rows)
    if outage_test:
        result["outages"], rows = outages(outage_test, rule, seed + 30000, trials)
        save_table(out / "outages.csv", rows)
    books = [b for b in (book, validation, outage_test) if b is not None]
    result["visits"], rows = compare_visits(books, rule, seed + 40000, trials)
    save_table(out / "visits.csv", rows)
    save_json(out / "report.json", result)
    render(out, result)


def render(out: Path, result: dict):
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = files("dike").joinpath("support.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(template.replace("@@DATA@@", payload), encoding="utf-8")
    english = files("dike").joinpath("support-en.html").read_text(encoding="utf-8")
    style = template.split("<style>", 1)[1].split("</style>", 1)[0]
    (out / "english.html").write_text(
        english.replace("@@STYLE@@", style).replace("@@DATA@@", payload), encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Create a synthetic 12-month renewal experiment")
    prepare.add_argument("--seed", type=int)
    submit = sub.add_parser("submit", help="Lock decisions for this month only")
    run = sub.add_parser("run", help="Review monthly packets through a configured API, up to the call limit")
    run.add_argument("--llm", type=Path, required=True)
    status = sub.add_parser("status", help="Regenerate the current review packet")
    compare = sub.add_parser(
        "compare", help="Replay a completed book and study voluntary participation offline"
    )
    for cmd in (prepare, submit, run, status, compare):
        cmd.add_argument("directory", type=Path)
    submit.add_argument("response", type=Path)
    compare.add_argument("--out", type=Path, required=True)
    compare.add_argument("--seed", type=int, default=20261227)
    compare.add_argument("--trials", type=int, default=100)
    compare.add_argument("--rulebook", type=Path, help="JSON policy with a continuity section")
    compare.add_argument(
        "--validation", type=Path, help="A second completed scenario for independent testing"
    )
    compare.add_argument(
        "--outage-test", type=Path, help="A third completed scenario for moving donation interruptions"
    )
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            seed = args.seed if args.seed is not None else secrets.randbelow(2**31)
            book = RenewalBook.create(args.directory, seed)
            print(f"Scenario {book.state['scenario']}")
        else:
            book = RenewalBook(args.directory)
        if args.command == "submit":
            book.commit(Decisions.model_validate_json(args.response.read_bytes()), "manual")
        if args.command == "run":
            planner = Planner.load(args.llm)
            try:
                book.run(planner)
            finally:
                book.publish()
                print(f"API requests attempted: {planner.calls}")
        if args.command == "compare":
            rules = Rulebook.model_validate_json(args.rulebook.read_bytes()) if args.rulebook else Rulebook()
            other = RenewalBook(args.validation) if args.validation else None
            challenge = RenewalBook(args.outage_test) if args.outage_test else None
            study(book, rules, args.seed, args.trials, args.out, other, challenge)
            print(f"Open {args.out/'index.html'}")
            return
        packet = book.publish()
        if packet:
            print(f"Month {packet['month']}. Review {args.directory/'packet.json'}")
        else:
            print("All decisions locked. Use compare to evaluate without more model calls.")
    except (ValidationError, KeyError, TypeError):
        parser.error("Invalid monthly review, study or configuration")
    except (OSError, ValueError, Unavailable) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
