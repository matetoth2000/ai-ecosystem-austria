"""Public regression cases for the private replay acceptance policy."""
from decimal import Decimal
import math
import unittest

from frozen_scores import COHORT_REFERENCE_ATOL, COHORT_SELECTED_ATOL, TRIAL_SELECTED_ATOL, compare_scores

CUTOFF = Decimal("-0.10212121864474141")


class FrozenScoreTests(unittest.TestCase):
    def compare(self, before, after, limit, cutoff=CUTOFF):
        def rows(scores):
            return [{"bvd_id": str(i), "state": "PROCESSABLE", "score": value,
                     "reason": "usable_text", "predictive_content_available": "True"}
                    for i, value in enumerate(scores)]

        return compare_scores(rows(before), rows(after), "score", total=len(before),
                              scored=len(before), atol=limit, cutoff=cutoff)

    def test_inclusive_boundary_for_each_limit(self):
        for limit in (TRIAL_SELECTED_ATOL, COHORT_SELECTED_ATOL, COHORT_REFERENCE_ATOL):
            for difference in (limit / 2, limit):
                with self.subTest(limit=limit, difference=difference):
                    result = self.compare(["0"], [repr(difference)], limit)
                    self.assertEqual(result["changed"], 1)
                    self.assertEqual(result["max_absolute_difference"], difference)
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "exceeds"):
                self.compare(["0"], [repr(math.nextafter(limit, math.inf))], limit)

    def test_cutoff_flip_within_each_limit(self):
        for limit in (TRIAL_SELECTED_ATOL, COHORT_SELECTED_ATOL, COHORT_REFERENCE_ATOL):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "Cutoff"):
                self.compare([str(CUTOFF)], [str(CUTOFF - Decimal("1e-18"))], limit)

    def test_rank_and_tie_changes_within_tolerance(self):
        for before, after in ((["0", "1e-17"], ["1e-17", "0"]), (["0", "0"], ["0", "1e-17"])):
            with self.subTest(before=before, after=after), self.assertRaisesRegex(ValueError, "Ranking or tie"):
                self.compare(before, after, TRIAL_SELECTED_ATOL)

    def test_nonfinite_or_missing_score_in_either_input(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e400", ""):
            for before, after in ((value, "0"), ("0", value), (value, value)):
                with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                    self.compare([before], [after], TRIAL_SELECTED_ATOL)

    def test_unscored_positions_and_eligibility(self):
        row = {"bvd_id": "C1", "state": "NO_EVIDENCE", "score": "",
               "predictive_content_available": "False"}
        other = {"bvd_id": "C2", "state": "PROCESSABLE", "score": "0",
                 "predictive_content_available": "True"}
        reference = [row, other]
        self.assertEqual(compare_scores(reference, reference, "score", total=2, scored=1,
                                        atol=TRIAL_SELECTED_ATOL)["unscored"], 1)
        for replacement in ({**row, "score": "0"}, {**row, "state": "PROCESSABLE"},
                            {**row, "predictive_content_available": "True"}):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                compare_scores(reference, [replacement, other], "score", total=2, scored=1,
                               atol=TRIAL_SELECTED_ATOL)


if __name__ == "__main__":
    unittest.main()
