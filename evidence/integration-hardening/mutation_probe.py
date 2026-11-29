"""Run the existing exact fold oracle with altered accounting in this process."""

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

from server.match_history import CompletedHand  # noqa: E402
from test_match_history import MatchHistoryTests  # noqa: E402


def run():
    return unittest.TextTestRunner(stream=io.StringIO()).run(
        MatchHistoryTests("test_exact_fold_and_next_hand_opening_for_both_rulesets")
    )


if __name__ == "__main__":
    baseline = run()
    assert baseline.testsRun == 1 and baseline.wasSuccessful()
    wire = CompletedHand.wire

    def misattribute_net(self):
        frame = wire(self)
        net = frame["net"]
        frame["net"] = {"A": net["B"], "B": net["A"]}
        return frame

    with patch.object(CompletedHand, "wire", misattribute_net):
        mutated = run()
    assert mutated.testsRun == 1 and not mutated.errors, mutated.errors
    assert len(mutated.failures) == 2
    for case, output in mutated.failures:
        assert "AssertionError" in output and "'net'" in output
        print(f"Detected swapped seat net changes in {case}")
    restored = run()
    assert restored.testsRun == 1 and restored.wasSuccessful()
    print("Exact fold oracle passed before and after the in-process mutation.")
