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

    def test_count_driven_trigger_19_silent_20_wakes(self):
        ids19 = [f"r{i}" for i in range(19)]
        ids20 = ids19 + ["r19"]
        self.assertFalse(loop.should_wake(ids19, {}))
        self.assertTrue(loop.should_wake(ids20, {}))

    def test_consumed_records_do_not_retrigger(self):
        records = [rec(f"r{i}", "3分タイマー") for i in range(20)]
        report = {"result": "gate_passed", "adopted": 20}
        state = loop.update_trigger_state({}, records, report, 20)
        ids = [r["requestId"] for r in records]
        self.assertFalse(loop.should_wake(ids, state))
        self.assertFalse(loop.should_wake(ids + [f"n{i}" for i in range(19)],
                                          state))
        self.assertTrue(loop.should_wake(ids + [f"n{i}" for i in range(20)],
                                         state))

    def test_under_adopted_carries_over_with_deficit_pushout(self):
        # 20 pending, only 15 adopted (5 ambiguous): nothing consumed,
        # next wake needs 5 more records, not the next poll.
        records = [rec(f"r{i}", "3分タイマー") for i in range(20)]
        report = {"result": "no_change", "adopted": 15}
        state = loop.update_trigger_state({}, records, report, 20)
        ids = [r["requestId"] for r in records]
        self.assertEqual(state.get("consumed_ids") or [], [])
        self.assertFalse(loop.should_wake(ids, state))
        self.assertFalse(loop.should_wake(ids + [f"n{i}" for i in range(4)],
                                          state))
        self.assertTrue(loop.should_wake(ids + [f"n{i}" for i in range(5)],
                                         state))

    def test_gate_rejected_consumes_and_resets_threshold(self):
        records = [rec(f"r{i}", "3分タイマー") for i in range(25)]
        report = {"result": "gate_rejected", "adopted": 25}
        state = loop.update_trigger_state({}, records, report, 20)
        ids = [r["requestId"] for r in records]
        self.assertFalse(loop.should_wake(ids, state))
        self.assertEqual(report["pending"], 0)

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
