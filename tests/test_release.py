"""Verify public data, offline exports and the installed command-line interface."""

import csv
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dike.export import export
from dike.scenarios import RunConfig

DOCS = Path(__file__).resolve().parents[1] / "docs"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class ReleaseTests(unittest.TestCase):
    def test_public_data_reconciles_and_contains_matched_seeds(self):
        for filename, column, expected in [
            ("pairs.csv", "item_order", {"list", "flexible"}),
            ("gifts.csv", "gift", {"food", "cash"}),
        ]:
            data = rows(DOCS / filename)
            pairs = {}
            self.assertEqual(len(data), 800)
            for row in data:
                key = (row["scenario"], int(row["seed"]))
                pairs.setdefault(key, set()).add(row[column])
                self.assertEqual(
                    int(row["cash_donated"]),
                    sum(
                        int(row[k]) for k in ("purchase_cost", "delivery_cost", "audit_cost", "closing_cash")
                    ),
                )
                self.assertEqual(
                    int(row["units_donated"]) + int(row["units_purchased"]),
                    sum(int(row[k]) for k in ("units_dispatched", "units_expired", "closing_stock")),
                )
                self.assertEqual(
                    int(row["units_dispatched"]), int(row["units_delivered"]) + int(row["units_missing"])
                )
            self.assertEqual(len(pairs), 400)
            self.assertEqual({s for _, s in pairs}, set(range(20261226, 20261326)))
            self.assertEqual(len({name for name, _ in pairs}), 4)
            self.assertTrue(all(labels == expected for labels in pairs.values()))

    def test_default_export_matches_the_public_first_pair(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            page = export(RunConfig(), ["winter"], out)
            self.assertNotIn("@@ARCHIVE@@", page.read_text(encoding="utf-8"))
            for name in ("pairs.csv", "gifts.csv"):
                wanted = [
                    r for r in rows(DOCS / name) if r["scenario"] == "Cold snap" and r["seed"] == "20261226"
                ]
                self.assertEqual(rows(out / name), wanted)
            with self.assertRaises(FileExistsError):
                export(RunConfig(), ["gap"], out)

    def test_short_run_wraps_seed_and_skips_day_eight_donations(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            export(RunConfig(days=1, seed=2147483647, flexible=True), ["community"], out, 2)
            reports = rows(out / "pairs.csv")
            self.assertEqual([r["seed"] for r in reports], ["2147483647", "2147483647", "0", "0"])
            self.assertEqual([r["item_order"] for r in reports], ["list", "flexible"] * 2)
            self.assertFalse((out / "gifts.csv").exists())

    def test_cli_manual_donations(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "dike",
                    "--scenario",
                    "gap",
                    "--days",
                    "9",
                    "--add",
                    "8",
                    "Cash",
                    "330",
                    "--add",
                    "9",
                    "Food",
                    "6",
                    "--out",
                    folder,
                ],
                check=True,
            )
            data = json.loads((out / "gap.json").read_text(encoding="utf-8"))
            current = data["report"]["summary"]
            original = next(item["summary"] for item in data["compare"] if item["changes"] == {"extras": []})
            self.assertEqual(current["cash"] - original["cash"], 330)
            self.assertEqual(current["goods"] - original["goods"], 6)
            self.assertFalse((out / "gifts.csv").exists())
