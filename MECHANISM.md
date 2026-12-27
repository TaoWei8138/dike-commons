# How a rule becomes a delivery

Every day has two decisions. What is feasible with today's resources? Among feasible plans, whose needs take priority? A third question belongs to participants. When should they change how the second decision is made?

The v0.1.0 release provides the rule-based baseline. In application review the model judges what is needed before matching. Monthly reviews add duration, changing circumstances and renewal. In daily dispatch the model chooses specific household and item pairs after eligibility checks.

## Blind application review

[Generate synthetic applications](dike/claims.py) with a private need and deadline, a statement, a visit and another station's receipt. Visits can be stale, receipts can refer to the same goods and a callback can be wrong. Approximately half of the applications request the actual gap, a quarter exaggerate it and a quarter have no gap. This is a stress mix. A gap of zero reveals nothing about a real person's intent.

The [reviewer](dike/review.py) sees the application ID, item, requested quantity, statement and available evidence. The model decides full approval, a smaller quantity, a specific request for evidence or a denial. For a positive award it selects tonight, tomorrow or three days from now. There is no administrator-assigned hardship score. Validation checks every ID, amount, priority and citation. Denials need current records supporting zero need. A missing callback cannot establish zero need. A failed API batch stays pending. Completed batches survive a restart.

Only show the current `packet.json` to an offline reviewer. Submit the whole packet or a consecutive prefix. For each application include one decision. The example below assumes R123 requests more than one unit and A and B are available.

```json
{"reviews":[{"id":"R123","decision":"partial","units":1,"priority":"today","sources":["A","B"],"reason":"Current records support one urgent unit."}]}
```

Locked initial decisions determine the callback set. The engine adds every reduced, deferred or declined case to a random sample of a quarter of all files. The follow-up reviewer must cite C, including an unsuccessful contact. Optional wording pairs change the ID and presentation only. They never join the delivery queue. The seed, evidence and decisions are reproducible locally. The file digests detect accidental edits. A person with access to the directory can reconstruct the answers, so the experiment depends on the reviewer seeing only the current packet.

[Replay the awards](dike/review_trial.py) against identical donations and quotes. The operational request carries no private need or deadline. Each household can receive one item per day. A revision takes effect the next day or later if verification has to wait for money. Earlier deliveries are never clawed back. The eight comparisons include accepting all claims, simple deductions, initial and revised judgments, a callback charge of five credits and protecting a feasible first shipment for urgent arrivals. The simple callback comparator uses the same files selected for model review. It does not test independent callback selection.

Useful items are capped at each household's real gap. An emergency counts as reached on time only if it actually received something on the intake day. A deferred case never counts as a correct resolution. This experiment assumes perfect delivery and normally funds callbacks separately. Additional supply trials measure sensitivity to donations and quotes. They reuse a single set of application decisions.

## Assisted intake and private records

Someone reports a neighbor is out of water and says they have not been inside. The reporter can earn recognition for that accurate account even if the neighbor has plenty of water. A helper's unauthorized change cannot create an adverse record for the applicant.

1. A tip opens an outreach case. [The desk](dike/agency.py) assumes a stable local person ID and merges duplicate tips for one person, item and day. The person can confirm through a phone call, a paper form or a visit with an independent witness, replace a helper or return to direct intake. The original date stays. The helper cannot collect the goods or redirect them. A missing confirmation leaves a case in outreach.
2. Only the confirmed application reaches the model. Identity, channel, role history and recognition cannot set the award, urgency, destination, voting rights or dispatch priority. Newcomers enter on the same terms. The access trial checks identical packets on four routes, then reuses decisions. It separately models delayed contact and limited same-day home visits.
3. Keep two private records per person. Applicants answer for their own confirmed statements. Helpers answer for consent and faithful transcription. Independent confirmation of accuracy, proactive correction or honest uncertainty earns the same acknowledgement. Count at most one period per role toward recognition, initially three of the last six. No cash, public ranking or inspection exemption follows.
4. A missing document, denial or failed delivery cannot establish misconduct. Two independent records must specifically attribute deliberate misrepresentation to that person in that role. Conflicting favorable evidence leaves the case unresolved. The default adds automatic review from a fresh source before any follow-up flag. Reviewers are distinct from the applicant, helper and witness. Distinct identifiers alone cannot establish independence.
5. The sole adverse effect is priority for an additional check in the next two periods. Initially each role has half the inspection slots and at least half of each pool stays random. Fractions rotate across periods. Unused capacity moves only if there are too few files in a role. A phone, paper, in-person or online challenge suspends the flag. Fresh evidence must confirm it to reinstate it. Its original expiry cannot be extended by the appeal.

### Compare inspection rules

[The inspection experiment](dike/agency_trial.py) draws 24 fictional pairs per period for 12 periods. It compares a lottery, joint liability, separate roles, automatic review and shared errors masquerading as independent evidence. Potential observations are drawn before choosing inspections. Budgets count role checks. Each uses two records. Every appeal or automatic review costs one additional record. Report residual false findings, omissions, extra checks on previously innocent roles and total records read together.

The two source reports each detect deliberate behavior with probability 0.82. For a good-faith act a common error occurs with probability 0.01. Otherwise each report wrongly flags it with probability 0.02, confirms good faith with probability 0.78 or stays inconclusive. Independent review and appeals each confirm a true fault with probability 0.9 and incorrectly confirm a false one with probability 0.01. The shared-error variant lets the third source inherit the common mistake. Appeals occur in 80% of wrong findings and 30% of correct ones. All are assumptions. The experiment cannot establish actual participation, source independence, coercion resistance or an equilibrium.

The paired volunteer check holds the same helper's actions and lottery fixed. Only their applicants' reports change, from all accurate to all deliberately exaggerated, with clear evidence and no applicant appeals. Compare inspections, acknowledgements and final recognition across both worlds. Even with separate records, shared inspection capacity can divert opportunities to earn recognition. Switch between shared and role-specific capacity to see the cost of isolating those opportunities. The council may set `applicant_share` from 25 to 75 percent.

The council can amend `Rulebook.care`. Export `council.active.policy.model_dump_json()` and pass the saved file with `--rulebook`. For example, a candidate JSON file containing `{"care":{"random_share":75}}` reserves at least three quarters of inspection slots for random selection. The inspection report compares the variants and highlights the configured separate or automatic policy. The dispatch trial still measures delivery outcomes. Participants must consider inspection results separately. [中文机制说明](ASSISTED_REVIEW.zh-CN.md)

## Monthly support

Suppose a family applies for three parcels a month, finds a temporary source of food and pauses. When the family next needs help, its sponsor has stopped paying. The design separates three questions. What does this household currently authorize and need? Which future deliveries have money behind them? To whom may each contribution go?

### A plan can change

[The renewal book](dike/renewal.py) creates 30 fictional households over 12 months. Twelve start with longer spells. Both initial and renewed requests can exceed the hidden gap. Each packet presents the current statements, up to two fallible observations, the previous approved quantity and the requested consent period. Earlier decisions are fixed before releasing the next packet. The seed regenerates the cases and must stay with the experimenter during review. The local checks detect accidental changes. Anyone with the files can reconstruct the answers.

The reviewer approves up to three months, offers one parcel for one month while checking, asks for more evidence, or pauses. A voluntary withdrawal supersedes an existing award. Any other pause requires two current records agreeing on zero. If unreachable, the family can receive a bridge only with prior authorization and an effective previous plan. Missed contact carries no adverse record. The reviewer can be wrong even if both sources agree. A separate follow-up simulation can restore a missing first parcel for the following month on positive agreement, successful contact and unexpired consent.

A family may lower its request without losing the remaining quantity to an automatic taper. A fresh approval within the return window has a modeled 94% chance of timely processing, compared with 50% after restarting. A one-month delay can consume the entire term. These are assumptions about processing. Actual delivery still depends on resources.

### A promise needs a deposit

[The monthly ledger](dike/continuity.py) keeps one delivered parcel equal to one unit. Gifts in kind expire at month end. The model of named sponsorship allows only one active sponsor per household and up to eight scheduled months. A willing substitute may cover a missed named payment for up to two months, one parcel per month. A returning sponsor cancels the substitute before debit. Neither can pay for an inactive household or transfer its allocation elsewhere.

1. Honor prior cash-backed first parcels. A valid directed delivery can meet the same commitment once. Release a canceled installment only on withdrawal. A missing commitment stops the replay.
2. In the rolling plan, reserve an initial share of current capacity for urgent households never served. Unused slots immediately return to the shared pool. Then favor those who waited, previous recipients and urgent cases, with a seeded lottery for ties.
3. Once every current approval has a first parcel, use only unencumbered deposited cash to back later first parcels within that approval. The policy limits the horizon and caps newly locked cash as a share of current inflows. Finish additional units in passes. The optional completion preference favors households one unit short within a pass.
4. A fixed project contract normally pays monthly. In the advance experiment the donor voluntarily deposits the same annual amount up front. Normally one unit is released each month. Below half of expected regular payments, the fund may release enough to cover an observed shortfall in first parcels. Release any remainder in the last month. A vote cannot authorize a donor debit.

Each monthly close reconciles receipts, expenditure, available cash, backing and inventory. Over the full year, opening commitments are zero. Every issued commitment must be met or voluntarily released. An approval alone does not promise delivery.

### Test changes before voting

[Run the study](README.md#keep-support-going) with one to three separately reviewed populations. The baseline interruption stops ordinary and original named payments in months 6 and 7. The project grant, substitute sponsors, spot donations and perishable goods remain possible. The matched monthly and rolling paths share the same receipts. Adding substitutes can bring in new resources, so compare total receipts too.

- **First cohort.** Screen policy combinations on one set of interrupted donation paths. Keep continuity, timely first aid to new emergencies and useful units reaching households needing at least three at or above the reference means. Keep at least 99% of useful units overall. Among qualifying rules maximize full household-months, breaking ties by continuity and useful units. A second selection also protects the count of backed promises. Lock both before drawing fresh donation paths.
- **Second cohort.** Test those same amendments without fitting again. Compare unrestricted extra cash with two segregated accounts. One pays only positive differences between a shadow amendment and the original plan. The other covers missing first parcels for urgent or continuing households and can widen access when ordinary receipts fall below a threshold. Both require real deposits in the simulation and preserve each original award by construction. The annual cost of covering every positive difference is known only in hindsight.
- **Third cohort.** Interrupt project payments as well as ordinary and named payments for each possible pair of consecutive months. Compare the same six added units in unrestricted cash or a first-parcel fund. Vary the opening threshold and order of the special fund, and test whether prior receipt followed by a voluntary pause preserves the previous tie break once on a timely approved return. The timing windows share households and random draws. Treat additional comparisons after seeing the results as exploratory.

[Same-month contact](dike/reconnect.py) is a separate counterfactual on positive requests approved for zero units. A fresh opt-in and two new, matching positive observations can authorize one parcel from the first-parcel fund after regular claims. It cannot reactivate a sponsor, change the old decision or extend a term. A visit reaches 60% of previously unreachable applicants and 85% of others by assumption. Of those reached, 90% consent. Each record is missing 10% of the time and wrong 10% of the time. Stress tests halve reach or secretly copy half the second records. Count attempts and displacement from other supplements as costs. No visit labor is charged against food.

Continuity counts adjacent months in which a household truly needed help both times and received at least one parcel both times. Three consecutive months contribute two pairs. Full coverage counts household-months meeting the entire gap. A new emergency is the first month of actual need, if urgent then. No household credit score enters any of these measures. Simulated truth is used to generate noisy evidence and to score finished paths. Allocation never queries it.

### Why volunteer or reduce a claim?

[The separate learning experiment](dike/participation.py) gives each simulated household a choice between reporting a reduction from two units to one and keeping the previous claim. Define detection probability as the initial check rate plus the remaining share times the supplemental check rate times the usefulness of fresh evidence. Expected extra utility from keeping the claim is the chance of escaping detection times the sum of surplus value and the expected value of retaining a place, minus the cost saved by a short update. Both choices keep the needed first unit.

Each population contains 24 households and 24 helpers. Helpers value completing an act of assistance and bear time costs. Joint liability adds work when a paired applicant is caught. The desk can take over some work. A helper who alters a statement may gain privately if confirmation and review both fail. Learners try each action and update only from their own outcomes over 120 decisions. Random exploration falls from 25% to 5%. Supplemental checks can delay genuine claims. The report estimates that burden separately.

These utilities, error rates and processing times are assumptions. The learning game does not feed back into the monthly caseload and does not establish a truthful equilibrium. The council may amend `Rulebook.continuity`. Drafts change procedures, never individuals or donor authorizations. The existing daily dispatch trial does not enforce these monthly safeguards automatically. Participants must examine the paired results before voting. [中文机制说明](CONTINUITY.zh-CN.md)

## Model allocation

On a day with a feasible dispatch, [the planner](dike/llm.py) receives the active priorities, eligible synthetic households, reasons for need, waiting times, remaining quantities, feasible item IDs, expiry dates, prices, the available purchasing budget and a reference assignment. Future events, audit draws, coordinates and donor identities stay local. The model returns a complete set of household–item pairs and a short explanation.

[Local validation](dike/delegation.py) rebuilds the reference from the day's opening balances, intake and quotes. Each item and household can appear once. Selected offers trigger purchases at the quoted prices. The plan must preserve the number of dispatches, cover at least as many urgent households and leave all delivery and audit reserves funded. The office repeats the check before authorization.

The default score gap is zero. Sort displaced and newly served households separately by descending priority score, then compare each pair. Each new score must be at least the displaced score minus the gap. A positive `--priority-gap` (up to 100) explicitly permits wider substitutions for that simulation. This parameter is set by the experimenter. The council still determines the priority weights in voting mode.

Trials and post-adoption observation windows use the reference procedure to evaluate policy changes. A rejected proposal, exhausted call allowance or provider failure leaves that day's full reference plan in effect. A transport or HTTP failure pauses further requests for the run. The program records a reason code for each day and returns a failure exit status when it tried the API and accepted no proposals.

Daily differences compare two plans at the same opening state. The independent control runs the entire timeline with rules alone. A different decision today can change tomorrow's inventory, waiting times and choices. A model may retain the reference plan, so check both the accepted and changed counts. Explanations are model-generated text and never authorize a dispatch.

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

The website's list-order experiment is a separate scenario switch. Ballots govern priorities, audit floors, assisted intake, continuity terms and procedure. To change the set of eligible items or the daily objective, propose an engine change and test it on paired runs. GitHub discussions do not change the running model.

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
