"""Run the Copilot's evaluation with the real model, which costs money:

    uv run --env-file .env -m evaluation                    every scenario, 3 times
    uv run --env-file .env -m evaluation CP-10 --runs 1     the ones named, once

It prints the scores and ends with an error unless the Copilot passes. It touches no
database but its own, and sends nothing."""

import argparse
import os
import sys

from evaluation.marks import passes, report
from evaluation.playing import play_all
from evaluation.scenarios import SCENARIOS
from evaluation.stage import MODEL_KEY, keep_only_the_model

RUNS = 3
# What an evaluation may spend, in US dollars, before it starts no more runs.
BUDGET = 0.50


def asked_for(arguments: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="evaluation", description=__doc__)
    parser.add_argument("scenarios", nargs="*", help="such as CP-10, or none for all")
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--budget", type=float, default=BUDGET, help="in US dollars")
    parser.add_argument("--answers", action="store_true", help="print every answer")
    return parser.parse_args(arguments)


def main(arguments: list[str]) -> int:
    """Play the scenarios asked for and print the scores."""
    options = asked_for(arguments)
    keep_only_the_model()
    if not os.getenv(MODEL_KEY):
        sys.exit(f"{MODEL_KEY} is missing. Add it to .env")
    names = [
        name
        for name in SCENARIOS
        if not options.scenarios or name.split()[0] in options.scenarios
    ]
    played = []
    for run in play_all(names, options.runs, options.budget):
        played.append(run)
        print(f"{run.scenario}, run {run.run}: ${run.cost:.4f}", flush=True)
        if options.answers:
            print("\n---\n".join(run.answers), flush=True)
    played.sort(key=lambda run: (names.index(run.scenario), run.run))
    print(f"\n{report(played)}")
    whole = len(played) == len(names) * options.runs
    if not whole:
        print("NOT FINISHED: the budget ran out")
    return 0 if whole and passes(played) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
