#!/usr/bin/env python3
"""Regression tests for Classico clip rotation."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from scripts.montage.create_one import select_sequences


class SelectionTests(unittest.TestCase):
    def make_clips(self, count):
        return [
            {"id": f"clip-{i}", "name": f"clip-{i}.mp4", "modified_ts": 1000 - i}
            for i in range(count)
        ]

    def test_three_distinct_sequences_with_five_to_twelve_clips(self):
        for count in range(5, 13):
            with self.subTest(count=count):
                sequences = select_sequences(
                    self.make_clips(count), {"clips": {}}, "20261215"
                )
                self.assertEqual(len(sequences), 3)
                signatures = [frozenset(x["id"] for x in seq) for seq in sequences]
                self.assertEqual(len(set(signatures)), 3)
                for sequence in sequences:
                    self.assertEqual(len(sequence), 3)
                    self.assertEqual(len({x["id"] for x in sequence}), 3)

    def test_each_edit_mixes_newer_and_older_clips(self):
        sequences = select_sequences(self.make_clips(12), {"clips": {}}, "20261215")
        for sequence in sequences:
            dates = [x["modified_ts"] for x in sequence]
            self.assertLess(min(dates), max(dates))
            self.assertGreater(max(dates) - min(dates), 1)

    def test_previously_used_clips_are_deprioritized(self):
        clips = self.make_clips(6)
        history = {"clips": {f"clip-{i}": {"uses": 9} for i in range(3)}}
        sequences = select_sequences(clips, history, "20261215")
        first = {x["id"] for x in sequences[0]}
        self.assertTrue(first.intersection({"clip-3", "clip-4", "clip-5"}))


if __name__ == "__main__":
    unittest.main()
