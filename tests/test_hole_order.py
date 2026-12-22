"""Synthetic tests for mapping play-order hole scores to real hole numbers."""

import json
from pathlib import Path
import tempfile
import unittest

from eighteenbirdies import client as api

BASE_MS = 1767225600000


def played(start, count, holes=18):
    """Hole numbers in play order for a round of count holes starting at start."""
    first = 10 if holes == 9 and start >= 10 else 1
    return [first + (start - first + index) % holes for index in range(count)]


def shot_entries(holes, skip=(), start_ms=BASE_MS):
    entries = []
    clock = start_ms
    for hole in holes:
        clock += 600000
        if hole in skip:
            continue
        for _ in range(2):
            clock += 60000
            entries.append(
                {
                    "holeNumber": hole,
                    "timestamp": clock,
                    "stickTypeAndNumber": {"type": "IRON", "number": "7"},
                    "distanceInYards": 150,
                }
            )
    return entries


class HoleOrderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "export.json"

    def normalize(self, hole_strokes, shots):
        round_ = {
            "id": "round-synthetic",
            "timestamp": BASE_MS,
            "clubId": {"id": "course-synthetic"},
            "strokes": sum(value for value in hole_strokes if value),
            "score": 0,
            "holeStrokes": hole_strokes,
        }
        if shots is not None:
            round_["shotEntries"] = shots
        document = {
            "myData": {
                "clubData": {
                    "playedClubs": [{"clubId": "course-synthetic", "name": "Synthetic Course"}]
                },
                "activityData": {"roundCount": 1, "rounds": [round_]},
            }
        }
        self.path.write_text(json.dumps(document), encoding="utf-8")
        client = api.EighteenBirdiesClient.from_export(self.path)
        return client.rounds.list()[0]

    def scores_by_hole(self, item):
        return {hole["number"]: hole["strokes"] for hole in item["holes"]}

    def assert_mapped(self, item, order, scores):
        expected = dict(zip(order, scores, strict=True))
        self.assertEqual(self.scores_by_hole(item), expected)
        self.assertEqual([hole["number"] for hole in item["holes"]], sorted(order))
        for hole in item["holes"]:
            for shot in hole["shots"]:
                self.assertEqual(shot["hole_number"], hole["number"])

    def test_standard_start_on_first_hole_is_unchanged(self):
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5, 4, 6, 3, 5, 4, 5, 7, 4, 5]
        item = self.normalize(scores, shot_entries(played(1, 18)))
        self.assert_mapped(item, list(range(1, 19)), scores)
        self.assertEqual(item["coverage"]["scored_holes_without_shots"], [])

    def test_back_nine_start_rotates_scores_to_real_holes(self):
        order = played(10, 18)
        self.assertEqual(order, list(range(10, 19)) + list(range(1, 10)))
        scores = [3, 4, 5, 6, 4, 3, 5, 4, 6, 5, 4, 3, 6, 5, 4, 4, 5, 3]
        item = self.normalize(scores, shot_entries(order))
        self.assert_mapped(item, order, scores)
        by_hole = self.scores_by_hole(item)
        self.assertEqual(by_hole[10], 3)
        self.assertEqual(by_hole[1], 5)
        self.assertEqual(by_hole[9], 3)
        self.assertEqual(item["hole_score_total"], sum(scores))

    def test_shotgun_start_on_fourteen(self):
        order = played(14, 18)
        self.assertEqual(order[:5], [14, 15, 16, 17, 18])
        self.assertEqual(order[-1], 13)
        scores = list(range(3, 21))
        item = self.normalize(scores, shot_entries(order))
        self.assert_mapped(item, order, scores)

    def test_shotgun_start_with_untracked_starting_holes(self):
        # Started on hole 8; tracking began on hole 11 and holes 8-10 and 12
        # were never tracked, but the finishing hole 7 was tracked.
        order = played(8, 18)
        scores = list(range(4, 22))
        item = self.normalize(scores, shot_entries(order, skip={8, 9, 10, 12}))
        self.assert_mapped(item, order, scores)
        self.assertEqual(self.scores_by_hole(item)[8], 4)

    def test_shotgun_start_with_untracked_starting_holes_and_missing_finish(self):
        # Several starts fit; the finishing hole was not tracked either, so the
        # documented tie-break picks the hole after the last tracked hole.
        order = played(8, 18)
        scores = list(range(4, 22))
        item = self.normalize(scores, shot_entries(order, skip={6, 7, 8, 9, 10}))
        self.assertEqual(self.scores_by_hole(item)[6], scores[0])

    def test_late_tracking_on_normal_round_keeps_sequential_numbers(self):
        scores = list(range(3, 21))
        item = self.normalize(scores, shot_entries([15, 16, 17, 18]))
        self.assert_mapped(item, list(range(1, 19)), scores)

    def test_partial_front_nine_tracking_keeps_sequential_numbers(self):
        scores = list(range(3, 21))
        item = self.normalize(scores, shot_entries([1, 2, 3, 4, 5, 6, 7]))
        self.assert_mapped(item, list(range(1, 19)), scores)

    def test_missing_shots_fall_back_to_sequential_numbers(self):
        scores = list(range(3, 21))
        for shots in (None, []):
            with self.subTest(shots=shots):
                item = self.normalize(scores, shots)
                self.assert_mapped(item, list(range(1, 19)), scores)

    def test_shots_without_hole_numbers_fall_back(self):
        scores = list(range(3, 21))
        shots = [{"timestamp": BASE_MS + 1000}, {"holeNumber": None, "timestamp": BASE_MS + 2000}]
        item = self.normalize(scores, shots)
        self.assertEqual([hole["number"] for hole in item["holes"]], list(range(1, 19)))

    def test_inconsistent_shot_order_falls_back(self):
        scores = list(range(3, 21))
        item = self.normalize(scores, shot_entries([1, 2, 3, 18, 17]))
        self.assert_mapped(item, list(range(1, 19)), scores)

    def test_shots_without_timestamps_use_export_order(self):
        order = played(10, 18)
        shots = shot_entries(order)
        for shot in shots:
            del shot["timestamp"]
        scores = list(range(3, 21))
        item = self.normalize(scores, shots)
        self.assert_mapped(item, order, scores)

    def test_nine_hole_round_starting_on_first_hole(self):
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5]
        item = self.normalize(scores, shot_entries(played(1, 9, holes=9)))
        self.assert_mapped(item, list(range(1, 10)), scores)

    def test_nine_hole_round_starting_mid_front_nine(self):
        order = played(6, 9, holes=9)
        self.assertEqual(order, [6, 7, 8, 9, 1, 2, 3, 4, 5])
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5]
        item = self.normalize(scores, shot_entries(order))
        self.assert_mapped(item, order, scores)

    def test_back_nine_only_round_uses_holes_ten_to_eighteen(self):
        order = list(range(10, 19))
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5]
        item = self.normalize(scores, shot_entries(order))
        self.assert_mapped(item, order, scores)
        self.assertNotIn("shots_without_matching_hole_slot", item["coverage"]["issues"])
        self.assertEqual(item["coverage"]["scored_holes_without_shots"], [])

    def test_back_nine_only_round_starting_on_fourteen(self):
        order = played(14, 9, holes=9)
        self.assertEqual(order, [14, 15, 16, 17, 18, 10, 11, 12, 13])
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5]
        item = self.normalize(scores, shot_entries(order))
        self.assert_mapped(item, order, scores)

    def test_back_nine_only_round_without_shots_falls_back(self):
        scores = [4, 5, 3, 6, 4, 5, 4, 3, 5]
        item = self.normalize(scores, None)
        self.assertEqual([hole["number"] for hole in item["holes"]], list(range(1, 10)))

    def test_other_slot_counts_are_not_rotated(self):
        scores = [4, 5, 3]
        item = self.normalize(scores, shot_entries([2, 3, 1]))
        self.assertEqual([hole["number"] for hole in item["holes"]], [1, 2, 3])

    def test_unscored_slots_keep_null_after_rotation(self):
        order = played(10, 18)
        scores = [3, 0, 5, 6, 4, 3, 5, 4, 6, 5, 4, 3, 6, 5, 4, 4, 5, 3]
        item = self.normalize(scores, shot_entries(order))
        by_hole = self.scores_by_hole(item)
        self.assertIsNone(by_hole[11])
        self.assertEqual(by_hole[10], 3)
        self.assertEqual(item["holes_scored"], 17)


if __name__ == "__main__":
    unittest.main()
