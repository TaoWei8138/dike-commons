"""Learning experiments. The private returns here are hypotheses, not eligibility rules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np

from .policy import ContinuityPolicy

PEOPLE = 24
DECISIONS = 120
BLOCK = 20


@dataclass(frozen=True)
class Environment:
    # Utility relative to one necessary unit. No points are assigned for choosing honesty.
    verify: float = 0.55
    relapse: float = 0.60
    repeat: float = 0.94
    reapply: float = 0.50
    normal_cost: float = 0.09
    update_cost: float = 0.02
    resale_factor: float = 0.35
    confirmation: float = 0.9
    workload_factor: float = 0.65
    rework: float = 0.12
    independent_detection: float = 0.8
    false_dispute: float = 0.025

    def __post_init__(self):
        if not all(0 <= v <= 1 for v in asdict(self).values()):
            raise ValueError("Use normalized probabilities and costs between 0 and 1")


def detection(policy: ContinuityPolicy, env: Environment) -> float:
    return env.verify + (1 - env.verify) * policy.supplement_check_pct / 100 * env.independent_detection


def incentive(policy: ContinuityPolicy, env: Environment, surplus):
    """Expected extra private utility of keeping an unneeded unit instead of pausing it.

    Condition on a possible relapse next period. An incorrect claim detected before delivery
    is treated like a pause. Both choices keep the currently needed basic unit.
    """
    restart = env.repeat if policy.return_periods else env.reapply
    liquidity = env.resale_factor if policy.direct_fulfillment else 1.0
    saved = env.normal_cost - env.update_cost if policy.short_update else 0
    return (1 - detection(policy, env)) * (surplus * liquidity + env.relapse * (env.repeat - restart)) - saved


class Learners:
    """Each row learns only from its chosen action. No access to counterfactual utilities."""

    def __init__(self, shape: tuple[int, int], actions: int):
        self.q = np.zeros((*shape, actions))
        self.count = np.zeros((*shape, actions), dtype=int)

    def choose(self, explore, lottery, rate):
        # Try every action once. Break ties by an exogenous draw shared across policies.
        best = np.argmax(np.where(self.count == 0, 10.0, self.q) + lottery * 1e-9, axis=-1)
        roam = (self.count.min(axis=-1) > 0) & (explore < rate)
        return np.where(roam, np.argmax(lottery, axis=-1), best)

    def observe(self, action, payoff):
        index = (*np.indices(action.shape), action)
        self.count[index] += 1
        self.q[index] += (payoff - self.q[index]) / self.count[index]


def _play(seed: int, n: int, policy: ContinuityPolicy, env: Environment, *, joint: bool = False):
    """Two linked decisions per encounter. Material scarcity is measured in a separate replay."""
    # One independent, reproducible stream per simulated population.
    draws = np.stack([np.random.default_rng(seed + i).random((DECISIONS + 1, PEOPLE, 14)) for i in range(n)])
    actors = draws[:, 0]
    owner = Learners((n, PEOPLE), 2)
    helper = Learners((n, PEOPLE), 3)
    surplus = 0.1 + 0.45 * actors[:, :, 0]
    time = 0.42 + 0.24 * actors[:, :, 1]
    altruism = 0.2 + 0.7 * actors[:, :, 2]
    private_gain = 0.15 + 0.6 * actors[:, :, 3]
    liquid = env.resale_factor if policy.direct_fulfillment else 1.0
    due = env.repeat if policy.return_periods else env.reapply
    change = env.update_cost if policy.short_update else env.normal_cost
    work = time * (env.workload_factor if policy.assisted_readback else 1)
    profile = []
    for t in range(DECISIONS):
        u = draws[:, t + 1]
        # Randomly rotate pairings inside each population. No identity is an input to learning.
        matched = np.argsort(u[:, :, 0], axis=1)
        rate = 0.25 - 0.20 * t / (DECISIONS - 1)
        claim = owner.choose(u[:, :, 1], u[:, :, 2:4], rate)
        relay = helper.choose(u[:, :, 4], u[:, :, 5:8], rate)
        # A household previously needed two units. It now needs one. A temporary improvement
        # may reverse. No clawback, taxpayer score, moral bonus, fine or denial of basic aid.
        keep = claim == 1
        caught = keep & (u[:, :, 8] < detection(policy, env))
        excess = keep & ~caught
        returning = u[:, :, 9] < env.relapse
        restored = returning & (u[:, :, 10] < np.where(excess, env.repeat, due))
        utility = restored.astype(float) + excess * surplus * liquid - np.where(keep, env.normal_cost, change)
        owner.observe(claim, utility)

        # An offline relay task is also offered. The resident can always fall back to the desk.
        # Helping saves a trip. When the applicant overstates, a faithful helper is not responsible.
        # Helper-side tampering is a separate attempted diversion, not a second household award.
        blamed = np.take_along_axis(caught, matched, axis=1) if joint else False
        works = relay != 2
        alters = relay == 1
        completed = works & (u[:, :, 11] < 0.92)
        intercepted = alters & ((u[:, :, 12] < env.confirmation) | (u[:, :, 13] < env.verify))
        diverted = completed & alters & ~intercepted
        effort = works * work + env.rework * (intercepted.astype(float) + works * blamed)
        helper.observe(relay, completed * altruism + diverted * private_gain * liquid - effort)
        profile.append(
            {
                "update": ~keep,
                "extra": excess,
                "additional_checks": keep * (1 - env.verify) * policy.supplement_check_pct / 100,
                "returning": returning,
                "restored": restored,
                "relay": relay == 0,
                "decline": ~works,
                "alter": alters,
                "diversion": diverted,
                "help_completed": completed & ~alters,
                "desk_time": works * (time - work),
            }
        )

    rows = []
    for start in range(0, DECISIONS, BLOCK):
        segment = profile[start : start + BLOCK]
        means = {k: np.mean([x[k] for x in segment], axis=(0, 2)) for k in segment[0]}
        for i in range(n):
            rows.append(
                dict(seed=seed + i, through=start + BLOCK, **{k: float(x[i]) for k, x in means.items()})
            )
    gap = incentive(policy, env, surplus)
    # Check robustness to ignoring the alternative entirely. This calculation never updates the learner.
    return rows, dict(
        mean_gain=round(float(gap.mean()), 5),
        gain_positive=round(float(np.mean(gap > 1e-10)), 5),
        gain_tie=round(float(np.mean(np.abs(gap) <= 1e-10)), 5),
    )


def learn(seed: int, populations: int, policy: ContinuityPolicy, env: Environment = Environment()):
    if not 1 <= populations <= 250 or not 0 <= seed <= 2**31 - 1:
        raise ValueError("Choose 1–250 populations and a nonnegative 31-bit seed")
    original = ContinuityPolicy(
        return_periods=0,
        short_update=False,
        assisted_readback=False,
        direct_fulfillment=False,
        supplement_check_pct=0,
    )
    pause = original.model_copy(update={"return_periods": 2})
    short = pause.model_copy(update={"short_update": True})
    supported = short.model_copy(update={"assisted_readback": True})
    stress = replace(env, verify=0.15, confirmation=0.5, resale_factor=1.0, independent_detection=0)
    modes = {
        "joint": (original, env, True),
        "restart": (original, env, False),
        "return": (pause, env, False),
        "simple": (short, env, False),
        "support": (supported, env, False),
        "direct": (supported.model_copy(update={"direct_fulfillment": True}), env, False),
        "chosen": (policy, env, False),
        "stress": (policy, stress, False),
    }
    rows = []
    results = {}
    for mode, (rule, conditions, joint) in modes.items():
        data, advantage = _play(seed, populations, rule, conditions, joint=joint)
        series = []
        for end in range(BLOCK, DECISIONS + 1, BLOCK):
            block = [r for r in data if r["through"] == end]
            values = {
                k: round(float(np.mean([r[k] for r in block])), 5)
                for k in block[0]
                if k not in ("seed", "through")
            }
            series.append(dict(through=end, **values))
        results[mode] = dict(
            policy=rule.model_dump(),
            series=series,
            detection=round(detection(rule, conditions), 5),
            worst_gain=round(incentive(rule, conditions, 0.55), 6),
            genuine_delays_per_1000=round(10 * rule.supplement_check_pct * conditions.false_dispute, 2),
            **advantage,
        )
        rows.extend(dict(mode=mode, **r) for r in data)
    return dict(
        populations=populations,
        people=PEOPLE,
        rounds=DECISIONS,
        block=BLOCK,
        seed=seed,
        env=asdict(env),
        stress=asdict(stress),
        results=results,
    ), rows
