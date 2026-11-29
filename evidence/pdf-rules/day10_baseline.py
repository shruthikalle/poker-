"""Check whether the true starting commit could create a PDF-rule hand."""

import json
import subprocess

from poker.engine import new_game
from server.fixtures import fixed_pdf_deck

START = "c29badee2f21e6542c67a176304460b14cea13b6"


def main() -> None:
    files = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", START], text=True
    ).splitlines()
    assert files == ["README.md"], files
    hand = new_game(deck=fixed_pdf_deck())
    actual = {"stacks": hand.stacks, "pot": hand.pot, "actor": hand.actor}
    assert actual == {"stacks": (495, 490), "pot": 15, "actor": "A"}
    print(
        json.dumps(
            {
                "baseline_sha": START,
                "baseline_files": files,
                "baseline_pdf_hand_capability": "missing: no engine or executable check",
                "current_pdf_hand": actual,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
