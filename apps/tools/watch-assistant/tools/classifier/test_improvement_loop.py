import json
import unittest

import improvement_loop as loop


def rec(rid, text, executed=None, followup=False):
    return {"requestId": rid, "source": "watch", "text": text,
            "classifierLabel": executed or "other", "confidence": 0.95,
            "executedAction": executed, "utteredAtEpochMs": 1_700_000_000_000,
            "followupWithin60s": followup}


class ImprovementLoopTest(unittest.TestCase):
    def test_choice_mapping(self):
        self.assertEqual(loop.CHOICE_TO_LABEL["set_timer"], "timer")
        self.assertEqual(loop.CHOICE_TO_LABEL["stopwatch_start"], "stopwatch")
        self.assertEqual(loop.CHOICE_TO_LABEL["other"], "other")

    def test_ambiguous_dropped_and_negative_weighted(self):
        records = [rec("1", "タイマーのおすすめは", executed="timer"),
                   rec("2", "あれやって", followup=True)]
        audits = {"1": ("other", 0.97), "2": ("other", 0.55)}
        rows, stats = loop.select_training_examples(records, audits)
        self.assertEqual(stats["ambiguous_dropped"], 1)
        self.assertEqual(stats["negative"], 1)
        self.assertEqual(len(rows), loop.NEGATIVE_REPEAT)
        self.assertTrue(all(gold == "other" for _, gold in rows))

    def test_no_change_below_min_examples(self):
        report = loop.run([rec("1", "3分タイマー")],
                          {"1": ("timer", 0.99)}, min_examples=20, apply=False)
        self.assertEqual(report["result"], "no_change")
        self.assertFalse(report["applied"])

    def test_synthetic_demo_full_loop_and_no_text_in_report(self):
        report = loop.synthetic_demo()
        self.assertEqual(report["result"], "gate_passed")
        self.assertEqual(report["ambiguous_dropped"], 1)
        self.assertGreaterEqual(report["heldout_new"]["correct_exec"],
                                report["heldout_old"]["correct_exec"])
        self.assertLessEqual(report["heldout_new"]["false_exec"],
                             report["heldout_old"]["false_exec"])
        self.assertNotIn("タイマー", json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
