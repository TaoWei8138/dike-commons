"""Run with python -m examples.compare_rules from the source directory."""

from dike import Priorities, Rulebook
from dike.scenarios import RunConfig
from dike.series import run_series


def main():
    policies = {
        "Urgency first": Priorities(urgency=80, hardship=20, lottery=0),
        "Give waiting more weight": Priorities(urgency=20, waiting=60, hardship=20, lottery=0),
    }
    for seed in (20261226, 20261255):
        print(f"Cold snap, 30 days, seed {seed}")
        for label, priorities in policies.items():
            config = RunConfig(scenario="winter", days=30, seed=seed, policy=Rulebook(priorities=priorities))
            result = run_series(config)["summary"]
            print(
                f"  {label}: {result['families_served']} households reached, "
                f"{result['completed']} cases completed, "
                f"{result['critical_received']} urgent units delivered."
            )


if __name__ == "__main__":
    main()
