"""Repeated offline trials and optional paired reports with one model-backed run."""

from __future__ import annotations

import csv
import json
from importlib.resources import files
from pathlib import Path
from statistics import mean

from .llm import Planner
from .scenarios import RunConfig
from .series import compare_series, quoted_gifts, run_series

COLUMNS = {
    "cases": "cases",
    "families": "households",
    "families_served": "households_reached",
    "completed": "cases_completed",
    "pending": "open_cases",
    "requested": "units_requested",
    "unmet": "units_outstanding",
    "cash": "cash_donated",
    "goods": "units_donated",
    "bought": "units_purchased",
    "purchase_cost": "purchase_cost",
    "fees": "delivery_cost",
    "audit_spend": "audit_cost",
    "balance": "closing_cash",
    "issued": "units_dispatched",
    "received": "units_delivered",
    "critical_received": "urgent_units_delivered",
    "lost": "units_missing",
    "credited": "deliveries_credited",
    "reversed": "credits_reversed",
    "stock": "closing_stock",
    "expired": "units_expired",
    "max_age": "max_open_age_days",
    "cash_constrained_days": "days_cash_limited",
}
METRICS = {
    "received": "Units delivered",
    "completed": "Cases completed",
    "expired": "Units expired",
    "families_served": "Households reached",
}


def write_csv(path, header, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def summarize(title, pairs):
    results = []
    for measure, label in METRICS.items():
        a = [x[measure] for x, y in pairs]
        b = [y[measure] for x, y in pairs]
        diffs = [y - x for x, y in zip(a, b)]
        results.append(
            [
                title,
                len(pairs),
                label,
                round(mean(a), 2),
                round(mean(b), 2),
                round(mean(diffs), 2),
                sum(d > 0 for d in diffs),
                diffs.count(0),
                sum(d < 0 for d in diffs),
            ]
        )
    return results


def experiment(config: RunConfig, trials: int):
    """Reuse the first path. For each other seed change only the tested condition."""
    first = run_series(config)
    comparisons = compare_series(config, first)
    pairs, gifts, rows, donations = [], [], [], []
    for i in range(trials):
        params = config.model_copy(update={"seed": (config.seed + i) % (2**31)})
        base = first if i == 0 else run_series(params)

        def outcome(changes):
            if i == 0:
                return next(r["summary"] for r in comparisons if r["changes"] == changes)
            variant = RunConfig.model_validate({**params.model_dump(), **changes})
            return run_series(variant)["summary"]

        ordered, flexible = base["summary"], outcome({"flexible": not config.flexible})
        if config.flexible:
            ordered, flexible = flexible, ordered
        pairs.append((ordered, flexible))
        for label, summary in (("list", ordered), ("flexible", flexible)):
            rows.append([base["title"], params.seed, label, *[summary[k] for k in COLUMNS]])
        if config.days >= 8 and not config.extras:
            food, cash = quoted_gifts(base)
            donated, paid = [outcome({"extras": [gift.model_dump()]}) for gift in (food, cash)]
            gifts.append((donated, paid))
            for label, summary in (("food", donated), ("cash", paid)):
                donations.append(
                    [base["title"], params.seed, label, cash.amount, *[summary[k] for k in COLUMNS]]
                )
    item = {"report": first, "compare": comparisons, "sensitivity": summarize(first["title"], pairs)}
    if gifts:
        item["giving"] = summarize(first["title"], gifts)
    return item, rows, donations


def render(payload):
    template = files("dike").joinpath("viewer.html").read_text(encoding="utf-8")
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("@@ARCHIVE@@", raw)


def export_llm(config: RunConfig, planner: Planner, max_score_gap: int, out: Path):
    """Run exactly one provider-backed path and a separate offline control."""
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError("Choose an empty or new output directory.")
    baseline = run_series(config)
    report = run_series(config, planner=planner, max_score_gap=max_score_gap)
    rows = [("Rules only", baseline["summary"]), ("LLM with safeguards", report["summary"])]
    result = {"report": report, "compare": [{"label": label, "summary": values} for label, values in rows]}
    write_csv(
        out / "comparison.csv",
        ["allocator", *COLUMNS.values()],
        [[label, *[values[key] for key in COLUMNS]] for label, values in rows],
    )
    for filename, data in [("baseline.json", baseline), (config.scenario + ".json", result)]:
        (out / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    page = out / "index.html"
    page.write_text(render({config.scenario: result}), encoding="utf-8")
    return page, report


def export(config: RunConfig, scenarios: list[str], out: Path, trials: int = 1):
    if not (1 <= trials <= 1000):
        raise ValueError("Choose 1 to 1,000 trials.")
    if not scenarios or len(set(scenarios)) != len(scenarios):
        raise ValueError("Select one or more distinct scenarios.")
    configs = [RunConfig.model_validate({**config.model_dump(), "scenario": key}) for key in scenarios]
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError("Choose an empty or new output directory.")
    payload, rows, donations = {}, [], []
    for cfg in configs:
        print(f"Running {cfg.scenario} for {cfg.days} days with {trials} seed(s)…", flush=True)
        result, paired, gifts = experiment(cfg, trials)
        payload[cfg.scenario] = result
        rows.extend(paired)
        donations.extend(gifts)
        (out / f"{cfg.scenario}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    write_csv(out / "pairs.csv", ["scenario", "seed", "item_order", *COLUMNS.values()], rows)
    if donations:
        write_csv(out / "gifts.csv", ["scenario", "seed", "gift", "food_value", *COLUMNS.values()], donations)
    page = out / "index.html"
    page.write_text(render(payload), encoding="utf-8")
    return page
