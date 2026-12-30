"""Clear everything the Copilot remembers of one handler:
uv run --env-file .env -m agent.copilot.clear_notes HND-05"""

import argparse
import sys

from agent.checkpoints import checkpoint_pool
from agent.copilot import memory


def main(args: list[str]) -> None:
    """Clear the notes of the handler named on the command line, and nobody
    else's."""
    parser = argparse.ArgumentParser(
        prog="uv run -m agent.copilot.clear_notes",
        description="Clear what the Copilot remembers of one handler.",
    )
    parser.add_argument("handler_id", help="the handler, such as HND-05")
    handler_id = parser.parse_args(args).handler_id
    with checkpoint_pool() as pool:
        memory.set_up(pool)
        cleared = memory.clear(memory.store_on(pool), handler_id)
    if cleared:
        print(f"{handler_id}  {cleared} notes cleared")
    else:
        print(f"{handler_id}  has no notes: is that the handler's id?")


if __name__ == "__main__":
    main(sys.argv[1:])
