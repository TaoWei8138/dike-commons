# How a rule becomes a delivery

Every day has two decisions. What is feasible with today's resources? Among feasible plans, whose needs take priority? A third question belongs to participants. When should they change how the second decision is made?

The public v0.1.0 engine provides the rule-based baseline described here. The project's LLM allocation design calls for the model to produce a daily plan from the same verified inputs. The engine would validate eligibility, stock, budget and the adopted rules before any execution. Running both with identical incoming events would let contributors see which households benefit or wait longer.

## One simulated day

1. [Generate events](dike/scenarios.py). A seed, scenario, day and event source determine the external stream. A policy change does not reroll incoming cases, gifts or market quotes. Balances, waiting times and the orders exposed to risk can diverge.
2. [Check needs](dike/series.py). A household may have multiple cases. Choose one, preferring verified cases, then urgent cases, then older ones. Two matching findings are required. The simulation assumes identities and verification channels exist. Flexible order assumes consent to receive any outstanding item on the selected list. A different item never counts as a substitute.
3. [Rank the eligible households](dike/policy.py). The four integer weights sum to 100. The urgency signal is 0 or 1. The waiting signal is `wait / (wait + wait_half)`, with a default half point of two rounds. Hardship is `1 − poverty_score`, where 0 on the input scale means greatest hardship. Lottery position descends linearly from first to last. Version zero uses the lottery alone.
4. [Plan purchases](dike/market.py). Consider stock, local quotes, delivery range (20 km by default), expiry and audit capacity. Reserve funds for fulfillment. Maximize affordable dispatches today, favor higher ranked households when that count is achievable, then minimize procurement cost. A household can receive at most one unit per day. Future donations are unknown. This objective can leave nearly completed cases open.
5. [Dispatch and reconcile](dike/office.py). Separate roles plan, authorize, record evidence and settle. Cash pays for purchases, delivery fees and audits. Unsold market offers never enter inventory. Goods stay usable through their last valid day. Unmet needs carry forward. A next-day review can correct a disputed delivery.

## When is honest delivery a best response?

For a proposed contract, let `a` be the fraction audited and `f` the fee. With the default continuous simulation parameters the [expected carrier payoffs](dike/incentives.py) in simulated credits are

| Action | Expected payoff per order |
| --- | --- |
| Deliver | `0.98 × (1 − 0.05a) × f − 3` |
| Divert and forge evidence | `(1 − 0.85a) × f + 2` |
| Keep the goods without submitting proof | `2` |
| Decline | `0` |

The engine requires delivery to beat every modeled alternative by at least one credit. It reserves the fees plus 20 credits per audit. A contract can fail for lack of cash even when donated supplies are plentiful.

This is a local incentive check. It assumes a detection rate, a false alarm rate, a chance of lost proof and a private gain from diversion. It does not establish equilibrium across coalitions, voters or repeat interactions. The simulation deliberately injects failures even under a qualifying contract. A receipt and an actual delivery can disagree.

## How the rule can change

The [council](dike/council.py) starts with four groups of three simulated seats each. The [example](dike/demo.py) scripts their preferences and ballots. A donor's gift size gives no extra votes.

- **Draft.** A member can propose an amendment or revise another draft. A joint draft averages expressed priorities within each group, then across groups with equal weight. It needs at least two preferences and at least half the seats in each group.
- **Vote.** Members may approve multiple proposals. Initially each group must reach 60% of all its seats. Procedural changes also require at least two thirds in every group. Compare passing candidates by their weakest group support, then by equal-weight group average. A remaining tie keeps the current rule.
- **Trial.** For two days initially, compare both plans on the same available batch and budget. Only the current rule dispatches. The proposed plan must retain at least 80% of the current dispatch count on each day. The initial separate urgent-dispatch floor is zero. Both floors are amendable. A trial with no dispatch evidence cannot proceed.
- **Confirm and observe.** Fresh ballots are required. A confirmed amendment takes effect the next day. During the observation window the previous safeguards can restore the old policy as a new version. A candidate cannot lower its own approval threshold.

The website's list-order experiment is a separate scenario switch. Ballots govern priority, audit floors and procedure. To change the set of eligible items or the daily objective, propose an engine change and test it on paired runs. GitHub discussions do not change the running model.

## Design a comparison

Use [the example](examples/compare_rules.py) or `python -m dike --help`. Keep the seed, days and scenario fixed. Vary one condition. Report deterioration as well as gains.

| Option | Meaning |
| --- | --- |
| `--days`, `--seed` | 1–90 days and an integer seed from 0 to 2147483647 |
| `--weights U W H L` | Fix urgency, waiting, hardship and lottery weights for the run. Omit for scripted votes. |
| `--flexible`, `--no-buy` | Allow flexible order or disable procurement |
| `--cash-pct`, `--goods-pct` | Scale regular donations from 0 to 200 percent |
| `--add DAY TYPE AMOUNT` | Add Cash, Food, Water, Medicine (care kits) or Clothing. Extra gifts are unscaled. At most 14 extra physical units in any five consecutive days. |
| `--trials N --out DIR` | Run 1–1000 consecutive seeds per scenario. Use an empty directory. |

### Reading the reports

- In [pairs.csv](docs/pairs.csv), match rows by scenario and seed. Compare `list` with `flexible`. In [gifts.csv](docs/gifts.csv), compare an extra ten food units on day eight with an extra cash gift valued at that day's food quote. Market availability still limits purchases. Runs shorter than eight days or with manual gifts skip the latter comparison.
- `households_reached` counts distinct households receiving something. `cases_completed` counts lists satisfied in full. `units_delivered` uses simulated arrivals. `deliveries_credited` uses evidence. They can differ. `units_expired` counts spoiled stock.
- Check that donated cash equals purchase cost plus delivery cost, audit cost and closing cash. Donated and purchased units together equal dispatches plus expired units plus closing stock. Missing units are part of dispatches.
- JSON contains the first seed's `report` with daily events, cases, kits and rule versions, plus `compare` for single changes. The aggregate arrays `sensitivity` and `giving` list scenario, pair count, measure, first mean, second mean, mean difference and counts of increases, ties and decreases. A decrease in expiry is beneficial.
