"""The rule the oracle judges a cut by, on hand-made counters. Run: python3 -m unittest discover -s oracle"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cut import check, overlap_ms  # noqa: E402


def cut(sent, recv):
    """sent[i][j]: frames i had decided to send to j; recv[j][i]: frames j had read from i."""
    return {n: {"sent": sent[n], "recv": recv[n]} for n in sent}


class Check(unittest.TestCase):
    def test_nothing_in_flight_is_consistent(self):
        states = cut({"a": {"b": 5}, "b": {"a": 7}}, {"a": {"b": 7}, "b": {"a": 5}})
        self.assertEqual(check(states), ({}, []))

    def test_frames_still_in_flight_are_consistent(self):
        # b had sent 7 and a had read only 4 of them: three were on the wire, which a cut may hold.
        states = cut({"a": {"b": 5}, "b": {"a": 7}}, {"a": {"b": 4}, "b": {"a": 5}})
        self.assertEqual(check(states), ({}, []))

    def test_a_frame_received_and_never_sent_is_an_orphan(self):
        # b's point read 9 frames from a, and a's point had only decided to send 5: a's point is from earlier.
        states = cut({"a": {"b": 5}, "b": {"a": 7}}, {"a": {"b": 7}, "b": {"a": 9}})
        self.assertEqual(check(states), ({"a->b": 4}, []))

    def test_every_pair_is_judged_on_its_own(self):
        sent = {"a": {"b": 1, "c": 1}, "b": {"a": 1, "c": 1}, "c": {"a": 1, "b": 1}}
        recv = {"a": {"b": 1, "c": 3}, "b": {"a": 1, "c": 1}, "c": {"a": 1, "b": 2}}
        self.assertEqual(check(cut(sent, recv)), ({"c->a": 2, "b->c": 1}, []))

    def test_counters_of_different_lives_are_not_judged(self):
        # a was started again after b's point was taken of the old a: b's 900 frames are of a's life before.
        states = {
            "a": {"life": 2, "to_life": {"b": 7}, "from_life": {"b": 7}, "sent": {"b": 3}, "recv": {"b": 1}},
            "b": {"life": 7, "to_life": {"a": 1}, "from_life": {"a": 1}, "sent": {"a": 5}, "recv": {"a": 900}},
        }
        self.assertEqual(check(states), ({}, ["b->a", "a->b"]))

    def test_counters_of_the_same_lives_are_judged(self):
        states = {
            "a": {"life": 2, "to_life": {"b": 7}, "from_life": {"b": 7}, "sent": {"b": 3}, "recv": {"b": 1}},
            "b": {"life": 7, "to_life": {"a": 2}, "from_life": {"a": 2}, "sent": {"a": 5}, "recv": {"a": 4}},
        }
        self.assertEqual(check(states), ({"a->b": 1}, []))

    def test_a_point_that_counts_a_machine_outside_the_cut_is_not_passed(self):
        # b's point has read from c, and no point of c was read: the cut cannot be called consistent.
        states = cut({"a": {"b": 5}, "b": {"a": 7}}, {"a": {"b": 7}, "b": {"a": 5, "c": 1}})
        with self.assertRaises(KeyError):
            check(states)


class Overlap(unittest.TestCase):
    def test_every_machine_paused_at_once(self):
        timeline = {"a": {"stilled_at": 1_000, "resumed_at": 61_000}, "b": {"stilled_at": 21_000, "resumed_at": 71_000}}
        self.assertEqual(overlap_ms(timeline), 40.0)

    def test_a_machine_that_ran_again_before_another_was_paused(self):
        timeline = {"a": {"stilled_at": 1_000, "resumed_at": 11_000}, "b": {"stilled_at": 21_000, "resumed_at": 71_000}}
        self.assertEqual(overlap_ms(timeline), -10.0)

    def test_no_claim_without_the_worker_log_of_every_machine(self):
        self.assertIsNone(overlap_ms({}))
        self.assertIsNone(overlap_ms({"a": {"stilled_at": 1, "resumed_at": 2}, "b": {"paused_ms": 3}}))


if __name__ == "__main__":
    unittest.main()
