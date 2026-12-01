"""Run independent PDF oracles against temporary in-memory engine mutations."""

import json
import sys
from pathlib import Path
from types import ModuleType

from poker import engine as production
from server.fixtures import fixed_pdf_deck

ENGINE_SOURCE = Path(production.__file__).read_text()


def load_mutant(name: str, replacements: tuple[tuple[str, str], ...]) -> ModuleType:
    source = ENGINE_SOURCE
    for before, after in replacements:
        assert source.count(before) == 1, (name, before)
        source = source.replace(before, after, 1)
    module = ModuleType(f"poker.day11_mutant_{name}")
    module.__package__ = "poker"
    sys.modules[module.__name__] = module
    exec(compile(source, f"<day11-mutant-{name}>", "exec"), module.__dict__)
    return module


def move(engine: ModuleType, state, seat: str, action: str):
    result = engine.apply_action(state, seat, action)
    assert result.accepted, result.error
    return result.state


def winner_oracle(engine: ModuleType) -> None:
    state = engine.new_game(deck=fixed_pdf_deck())
    state = move(engine, state, "A", "call")
    state = move(engine, state, "B", "check")
    for _ in range(3):
        state = move(engine, state, "B", "check")
        state = move(engine, state, "A", "check")
    assert (state.winner, state.stacks) == ("A", (510, 490))


def wrong_turn_oracle(engine: ModuleType) -> None:
    state = engine.new_game(deck=fixed_pdf_deck())
    result = engine.apply_action(state, "B", "check")
    assert not result.accepted and result.state is state


def accounting_oracle(engine: ModuleType) -> None:
    state = move(engine, engine.new_game(deck=fixed_pdf_deck()), "A", "call")
    assert (state.stacks, state.pot) == ((490, 490), 20)
    assert sum(state.stacks) + state.pot == 1000


def burn_oracle(engine: ModuleType) -> None:
    state = move(engine, engine.new_game(deck=fixed_pdf_deck()), "A", "call")
    state = move(engine, state, "B", "check")
    assert (state.board, len(state.burn_cards)) == (("Ah", "Kh", "Qh"), 1)


def turn_increment_oracle(engine: ModuleType) -> None:
    state = move(engine, engine.new_game(deck=fixed_pdf_deck()), "A", "call")
    state = move(engine, state, "B", "check")
    state = move(engine, state, "B", "check")
    state = move(engine, state, "A", "check")
    state = move(engine, state, "B", "bet")
    assert (state.stacks, state.pot) == ((490, 470), 40)


CASES = (
    (
        "reverse_winner_comparison",
        (
            ("if scores[0] < scores[1]:", "if scores[0] > scores[1]:"),
            ("elif scores[1] < scores[0]:", "elif scores[1] > scores[0]:"),
        ),
        winner_oracle,
    ),
    (
        "remove_wrong_turn_guard",
        (
            (
                "if state.actor != player:\n        return frozenset()",
                "if state.actor != player:\n        pass",
            ),
        ),
        wrong_turn_oracle,
    ),
    (
        "omit_pot_credit",
        (("pot=state.pot + amount,", "pot=state.pot,"),),
        accounting_oracle,
    ),
    (
        "skip_board_burn",
        (('burn = 1 if state.ruleset != "legacy" else 0', "burn = 0"),),
        burn_oracle,
    ),
    (
        "use_ten_on_turn",
        (
            (
                'if state.ruleset != "legacy" and state.phase in ("turn", "river"):\n        return 2 * state.bet_unit',
                'if state.ruleset != "legacy" and state.phase in ("turn", "river"):\n        return state.bet_unit',
            ),
        ),
        turn_increment_oracle,
    ),
)


def main() -> None:
    results = []
    for name, replacements, oracle in CASES:
        oracle(production)
        mutant = load_mutant(name, replacements)
        try:
            oracle(mutant)
        except AssertionError:
            results.append(
                {"mutation": name, "production_oracle": "pass", "mutant_oracle": "fail"}
            )
        else:
            raise AssertionError(f"surviving mutation: {name}")
        finally:
            sys.modules.pop(mutant.__name__, None)
    print(
        json.dumps(
            {"ruleset": "pdf", "mutations_caught": len(results), "results": results},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
