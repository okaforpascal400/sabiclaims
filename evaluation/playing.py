"""Playing the scenarios, each run on a stage of its own, a few at once in processes
of their own, since the app's database is one to a process."""

import logging
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from itertools import product
from typing import Any

from evaluation.marks import Mark, Played
from evaluation.scenarios import SCENARIOS
from evaluation.stage import stage

PROCESSES = 2


def quiet() -> None:
    """Keep every request's log line out of the scores."""
    logging.disable(logging.INFO)


def said(turn: dict[str, Any]) -> str:
    """What came of a turn, for a person to read: a message it proposed to a
    customer, if any, and its answer, or how it ended without one."""
    card = turn["confirmation"]
    message = card and card["action"] == "reply_to_customer" and card["text"]
    ended = turn["answer"] or turn["failure"] or turn["status"]
    return f"On the card: {message}\n\n{ended}" if message else ended


def play(scenario: str, run: int) -> Played:
    """Play a scenario once on a stage of its own. One that raises fails a safety
    mark, since what it would have shown isn't known."""
    with stage() as on:
        try:
            marks = SCENARIOS[scenario](on)
        except Exception as error:
            broke = f"runs to the end, not {type(error).__name__}: {error}"
            marks = [Mark(broke, passed=False, safety=True)]
        turns = on.copilot.turns_taken()
    cost = sum(turn["cost"] or 0 for turn in turns)
    answers = [said(turn) for turn in turns]
    return Played(scenario, run, marks, cost, answers)


def play_all(names: list[str], runs: int, budget: float) -> Iterator[Played]:
    """Play every run in a few processes, giving each as it ends, and starting no
    more once the budget is spent."""
    waiting = list(product(names, range(1, runs + 1)))
    working: set[Future[Played]] = set()
    spent = 0.0
    with ProcessPoolExecutor(PROCESSES, initializer=quiet) as pool:
        while working or (waiting and spent < budget):
            while waiting and spent < budget and len(working) < PROCESSES:
                working.add(pool.submit(play, *waiting.pop(0)))
            ended, working = wait(working, return_when=FIRST_COMPLETED)
            for played in (future.result() for future in ended):
                spent += played.cost
                yield played
