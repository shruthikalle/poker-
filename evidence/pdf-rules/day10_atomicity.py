"""Compare a controlled mutable transition with the production PDF engine."""

import json
from dataclasses import asdict

from poker.engine import apply_action, new_game
from server.fixtures import fixed_pdf_deck


def main() -> None:
    state = new_game(deck=fixed_pdf_deck())
    for seat in ("A", "B", "A"):
        result = apply_action(state, seat, "raise")
        assert result.accepted
        state = result.state
    assert state.raise_count == 3

    before = asdict(state)
    rejected = apply_action(state, "B", "raise")
    production_unchanged = (
        not rejected.accepted and rejected.state is state and asdict(state) == before
    )
    assert production_unchanged

    # A controlled alternative: deduct first, then discover the raise cap.
    # This is deliberately unsafe and is never installed in the application.
    incremental = asdict(state)
    owed = max(state.contributions) - state.contributions[1]
    incremental["stacks"] = (state.stacks[0], state.stacks[1] - owed - 10)
    alternative_unchanged = incremental == before
    assert not alternative_unchanged

    print(
        json.dumps(
            {
                "scenario": "fourth preflop raise by B after three accepted raises",
                "expected": "reject and preserve every state field",
                "production": {
                    "accepted": rejected.accepted,
                    "state_unchanged": production_unchanged,
                },
                "controlled_incremental_alternative": {
                    "accepted": False,
                    "state_unchanged": alternative_unchanged,
                    "uncommitted_stack_delta": incremental["stacks"][1]
                    - state.stacks[1],
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
