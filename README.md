# Dike Commons

[简体中文](README.zh-CN.md) · [How the rules work](MECHANISM.md) · [Propose a rule](CONTRIBUTING.md) · [MIT](LICENSE)

**A project for large language model (LLM)-driven aid allocation under rules communities can change.**

Households, helpers, donors, delivery teams and observers can propose, test and revise rules. An LLM can read a fictional household's own account and imperfect supporting records, decide how many units to approve and how soon they are needed, or request more evidence. This review needs no hardship score from an administrator. The simulator validates the decision and matches awards to physical supplies and funds.

**[Get v0.2.0](https://github.com/TaoWei8138/dike-commons/releases/tag/v0.2.0)** · Download the full source ZIP for the animated village and multi-account app. The smaller demo ZIP contains the offline rule comparison only.

## Start the multi-account app

Use fictional data only. The app runs on your computer. It cannot verify identity, collect payments or deliver physical goods. Install with Python 3.12 from the source directory.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install ".[portal]"
python -m dike.portal
```

Open [Dike Commons](http://127.0.0.1:8765/) and choose **English**. Keep the terminal open. On macOS you can use **Start Dike.command** after installation. In Windows PowerShell activate the environment with `.venv\Scripts\Activate.ps1`.

- [**Run an aid organization**](http://127.0.0.1:8765/live) starts with three applications and empty shelves. The server advances every six seconds, with 16 cycles per month. Stop simulated gifts, give or apply, trace any allocation and propose changes in Community. Only generated households confirm receipt automatically. The clock continues while the server runs and the session is valid. After six simulated months it slows to five minutes per cycle. Speed it up at any time. Sessions last 12 hours. Signing out clears the space.
- **Try all four roles** opens a private practice space. Request a food parcel, switch to donor, contribute a parcel, then switch back to confirm receipt. Check the donor inbox. Choose **Next month** to test recurring support. Signing out ends this rehearsal.
- **Register** creates a persistent account with one role in the local shared organization. Use separate browser profiles to sign in simultaneously. Shared accounts follow calendar months. Records are stored in `runs/portal/commons.sqlite3` and survive restarts. This file contains readable application text. Keep it private.
- A **helper** creates a handover code. An applicant can confirm or decline. A **witness** can read the request back in person, record consent and give the applicant a private code for follow-up. A helper cannot authorize or collect aid.
- **Community** accepts proposals, comments and votes. The pilot lets members change the share for new urgent cases and the reserve cap. At least three role groups must join for the first ballot. A paired trial and second vote precede any change to future allocations.

### Follow a household in the village

The animated village in [Operations](http://localhost:8765/live) illustrates recent entries from your simulation. Click the donor to give, the review robot to open cases, or the courier to see allocation order. Select a household to follow its next events. The arrows step through earlier entries and **Go live** returns to the full stream. Replaying an animation never changes the ledger. The store count shows current public stock even during replay.

### Inspect a decision

Open the [case lab](http://127.0.0.1:8765/manage/cases) for 14 fictional cases over three months. ChatGPT made 17 individual judgments for these files, including three reassessments. The app reuses those decisions and runs the allocation engine for each step. It makes no external calls in the lab.

At [step 12](http://127.0.0.1:8765/manage/cases?step=12&view=rounds#workbench), two food parcels reach a queue of four. Inspect the priority rule, tie breaks and each delivery. Choose **Try a change** to adjust the share for first-time emergencies before a step, or to add a donation after it. The comparison shows who gains or loses a parcel. It never writes to member accounts or changes a community vote.

**Manager access.** In a separate browser profile, open [Local organization](http://127.0.0.1:8765/manage). The first launch generates a private access code beside the database, by default `runs/portal/commons.manager-access.txt`. Keep this file private. The manager can follow consented filings, decisions, queue snapshots, reserves, releases and receipts. Managers cannot make awards or vote. Draft statements and handover codes are hidden. A private four-role rehearsal has its own **Allocation desk**. Earlier pilot data may lack historical queues.

### Enable model review for new requests

Default practice approves the stated quantity and term without assessing the claim. For registered accounts, [configure a provider](#let-a-model-allocate-aid), stop the server and run `python -m dike.portal --llm llm.local.toml`. With explicit consent the provider receives fictional application text and request details. It can request clarification, approve temporary aid or set an amount and term. Stock and the current community rules determine actual allocations. One review uses one request, which may incur a charge. At the configured limit, requests wait. Invalid replies do not trigger automatic approval.

Add `--live-reviews` to include new participant filings in running simulations with per-filing consent. Pausing prevents new requests, though outstanding calls may finish. Generated households always reuse earlier ChatGPT decisions on matching files without consuming the API budget.

The separate experiments cover [blind review and assisted intake](#review-applications), [monthly aid and donation interruptions](#keep-support-going) and [model dispatch](#let-a-model-allocate-aid). The static demo retains the v0.1.0 rule-based baseline.

## Try the baseline

A family asks for warm clothing and food, in that order. Only food is in stock. If they agree, should they receive the food today?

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

## Review applications

Use your local configuration or [set it up below](#let-a-model-allocate-aid). The experimental applications, rubric and two new report interfaces are in Chinese.

```sh
python -m dike.review prepare runs/review --cases 36 --pairs 18 --intake-days 6 --days 14
python -m dike.review run runs/review --llm llm.local.toml --supply-trials 100
```

The template allows one potentially billable request per invocation. Each request covers up to six files by default. **Repeat the second command to resume.** The model sees current statements and documents only. After first decisions the engine tests alternate wording under fresh IDs and requests follow-up decisions with new evidence. Open `runs/review/index.html` for decisions, paired outcomes and daily accounts. The 100 replays reuse decisions and vary donations and quotes. They make no further API calls.

For offline review, share only `packet.json` with a reviewer, save a response in the format shown there and run `python -m dike.review submit runs/review answers.json` until complete. Keep `sealed.json` and `progress.json` local. Rebuild the report with `python -m dike.review status runs/review --supply-trials 100`.

## Support people without internet access

```sh
# Compare role-specific records without a key
python -m dike.agency_trial --out runs/agency
# Also compare assisted intake and outreach using a completed blind review
python -m dike.agency_trial --review runs/review --out runs/agency-access
```

Open the resulting `index.html` to vary inspection capacity. Helpers are accountable for faithful transcription. Applicants are responsible for the statements they personally confirm. Honest corrections and explicit uncertainty can earn the same private recognition as accurate reporting. A refusal or missing evidence cannot damage a record. [Read how the mechanism separates credit from aid](MECHANISM.md#assisted-intake-and-private-records).

## Keep support going

What should happen if a family needs three months of help, pauses after one, then asks to return just as a donor stops paying? [The continuity study](MECHANISM.md#monthly-support) separates a household’s approval, a cash-backed promise and a donor’s willingness to pay.

```sh
python -m dike.support prepare runs/families
python -m dike.support run runs/families --llm llm.local.toml
# Resume until the last monthly decision has been recorded, then replay offline
python -m dike.support compare runs/families --out runs/support --trials 100
```

The template allows one potentially billable request per invocation. The model sees only the current packet in Chinese. Repeat the second command to resume. For a fully offline review, give a reviewer only the current `packet.json` and use `python -m dike.support submit runs/families response.json` once per batch. Use `status` to regenerate the next packet. Keep the seed and decision files away from the reviewer until completion.

Open `runs/support/english.html` for the English overview or `runs/support/index.html` for the full Chinese replay. The original evidence and decisions stay in Chinese. A second completed population adds a test of the frozen amendments. A third moves a two-month donation gap across the year. All three use the same commands with distinct directories and seeds.

```sh
python -m dike.support compare runs/families --validation runs/second --outage-test runs/third --out runs/comparison
```

The reports compare unrestricted cash, a first-parcel reserve and a fund covering gains from an alternative allocation. Download a rule draft and use `--rulebook draft.json` with a new output directory to test it. The page never activates a proposal or charges a donor.

## Let a model allocate aid

After installing from this checkout, copy [llm.example.toml](llm.example.toml) to `llm.local.toml` if you need a new configuration. Enter the HTTPS base URL for your Chat Completions provider, model ID and API key there. Keep the private file local. The API key goes to the configured service in the Authorization header.

```sh
python -m dike --llm llm.local.toml --scenario winter --days 2 --weights 100 0 0 0 --out runs/llm-first
```

In this example day one has no funds. On day two the model chooses household and item pairs. With all weight on urgency, the model can use waiting time to distinguish equally ranked households. Choosing a market offer buys it in the simulation. The engine checks eligibility, delivery range, expiry, budget, priority, dispatch count and urgent coverage. Invalid plans revert to that day's rules.

Open `runs/llm-first/index.html` for the decision and explanation. Compare the full run against `baseline.json` in the **Compare rules** tab or `comparison.csv`. The model run records daily decisions in `winter.json`. Check the accepted and changed counts separately. The same seed reproduces external events, while model responses can vary.

The example configuration allows one billable request per run. Increase `max_calls` deliberately for longer experiments. Omit `--weights` to replay the council. The [delegation limits](MECHANISM.md#model-allocation) describe which days use the model and how to vary its discretion.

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

## What the rule-based baseline can tell us

The engine models proposals, group votes, trials, confirmation and rollback. The example members and ballots are scripted. Changing `--weights` fixes one policy for the whole run. The static replay shows saved results and helps draft proposals. Use the multi-account app above to vote and contribute simulated supplies.

All households, events, supplies and credits are fictional. Results depend on the model and the choices of participants. They cannot establish a uniquely fair rule, prove a game-theoretic optimum or justify decisions about real people. **Use fictional data only.**

[Read the mechanism](MECHANISM.md) · [Contribute in any language](CONTRIBUTING.md) · [Release history](CHANGELOG.md)
