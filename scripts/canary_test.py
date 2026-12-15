#!/usr/bin/env python3
"""Unit-test wrapper for the deterministic Canary Mission E2E Suite (scripts/canary.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import canary


class CanarySuiteTest(unittest.TestCase):
    def test_canary_a_happy_path_fast_lane(self):
        res = canary.canary_a()
        self.assertTrue(res["ok"])
        self.assertEqual(res["risk_tier"], "fast")

    def test_canary_b_ambiguous_ticket_escalation(self):
        res = canary.canary_b()
        self.assertTrue(res["ok"])
        self.assertTrue(res["snapshot"])

    def test_canary_c_review_fix_auto_promotion(self):
        res = canary.canary_c()
        self.assertTrue(res["ok"])
        self.assertTrue(res["promoted_to_full"])
        self.assertEqual(res["review_fix_rounds"], 1)


if __name__ == "__main__":
    unittest.main()
