# Dike Commons

[简体中文](README.zh-CN.md) · [How the rules work](MECHANISM.md) · [Propose a rule](CONTRIBUTING.md) · [MIT](LICENSE)

**A family needs warm clothing and food, in that order. Only food is available. If the family agrees, should it get the food today?**

Dike Commons is a simulation for people who want a say in how aid is distributed. Households, donors, delivery teams and observers can have different ideas of fairness. The aim is to let people propose a rule, examine who would wait longer, challenge the evidence and revise the rule together. Once a rule takes effect, the engine applies it without a dispatcher choosing individual recipients.

## Start with one decision

Download and extract the demo ZIP, then open **`index.html`** in a browser. In the source ZIP, open **[docs/index.html](docs/index.html)**. No account, server or Python required. On GitHub the HTML links open source files.

1. Select **Cold snap**. Compare waiting for the first item with accepting any outstanding item on the household’s verified list.
2. Select **Cases completed**. Each square represents the same 30 days under both rules. Look for a run where the usual trade-off disappears.
3. Replay the first run to follow individual requests and supplies. Write a proposal at the bottom of the home page and copy it into a GitHub issue. Nothing is submitted automatically.

### What happened in the cold snap?

Averages over 100 paired simulations, with the same incoming requests, regular gifts and market quotes in each pair.

| Outcome after 30 days | List order | Flexible order |
| --- | ---: | ---: |
| Households receiving at least one item | 51.21 | 61.10 |
| Cases with every item delivered | 41.61 | 36.42 |
| Units delivered | 115.38 | 124.25 |
| Units expired | 34.54 | 23.94 |

Flexible delivery reached more households in all 100 pairs. It completed fewer cases in 93. In seed `20261255`, both measures rose. **What would you change to help a family waiting for its last item?** A proposal can start with that question. No code required.

## Run a simulation

Use Python 3.12. From the extracted source directory containing `pyproject.toml`, run the following in a terminal. On Windows PowerShell, replace the activation line with `.venv\Scripts\Activate.ps1`.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m dike --scenario winter --out runs/first
```

Open `runs/first/index.html` for a self-contained English replay. Without `--out`, the command prints the daily ledger. Installation needs the Python dependencies. Simulations run locally.

```sh
# Add money and supplies during a cash shortfall
python -m dike --scenario gap --add 8 Cash 330 --add 9 Food 6

# Fix the weights for urgency, waiting, hardship and lottery at 20%, 60%, 20% and 0%
python -m dike --scenario flood --weights 20 60 20 0 --flexible

# Compare two priority policies on identical inputs
python -m examples.compare_rules
python -m dike --help
```

## Reproduce the published comparisons

```sh
python -m dike --scenario all --days 30 --seed 20261226 --trials 100 --out runs/repro
python -m unittest discover -s tests -v
```

Choose a new or empty output directory. The full experiment can take several minutes. Each scenario uses seeds 20261226 through 20261325. These are integers, not dates. Compare the output with [pairs.csv](docs/pairs.csv) and [gifts.csv](docs/gifts.csv). Each file contains 400 pairs. Each scenario’s JSON includes the first seed’s detailed history, alternative runs summarized for that seed and aggregate comparisons across seeds.

| Scenario | What changes |
| --- | --- |
| `community` | Everyday needs and donations fluctuate. |
| `flood` | Water becomes scarce as requests surge. Donors respond later. |
| `winter` | Households need clothing and care kits while food and water arrive. |
| `gap` | Cash donations pause on days 7–14. Delivery and audits still cost money. |

## What the first release can tell us

The engine models proposals, group votes, trials, confirmation and rollback. The example members and ballots are scripted. Changing `--weights` fixes one policy for the whole run. The website shows saved results and helps draft proposals. It does not collect votes or accept donations.

All households, events, supplies and credits are fictional. Results depend on the model and the choices of participants. They cannot establish a uniquely fair rule, prove a game-theoretic optimum or justify decisions about real people. **Use fictional data only.**

[Read the mechanism](MECHANISM.md) · [Contribute in any language](CONTRIBUTING.md) · [Release history](CHANGELOG.md)
