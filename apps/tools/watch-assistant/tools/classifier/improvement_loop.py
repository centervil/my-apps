#!/usr/bin/env python3
"""Classifier improvement loop (#346): audit -> learn -> gate -> report.

Records (utterance + classifier output + executed action) are audited by
the existing Decision 1 service (profile=voice_action) for semantic
match. No user feedback is required; follow-up behaviour is counted
only. Ambiguous audits (confidence < 0.90) never enter training.
Retraining is gated on the fixed held-out set: false executions must
not increase and correct executions must not decrease, otherwise the
candidate weights are discarded (old weights stay; rollback is git
history + redistribution).

Real utterances are personal data: records/state live outside the
repository, and reports contain counts only, never utterance text.

Usage:
  improvement_loop.py --records <private.jsonl> --state <private.json> \
      [--apply] [--min-examples 20]
  improvement_loop.py --synthetic-demo   # offline end-to-end proof

Audit endpoint/token come from DECISION_SERVICE_URL /
DECISION_SERVICE_TOKEN and are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_classifier as tc  # noqa: E402

CHOICE_TO_LABEL = {
    "set_timer": "timer", "set_alarm": "alarm",
    "stopwatch_start": "stopwatch", "stopwatch_stop": "stopwatch",
    "stopwatch_resume": "stopwatch", "stopwatch_reset": "stopwatch",
    "stopwatch_status": "stopwatch", "query_time": "time",
    "query_date": "date", "query_battery": "battery",
    "open_flashlight": "flashlight", "other": "other",
}
AUDIT_CONFIDENCE_MIN = 0.90
NEGATIVE_REPEAT = 4   # executed-but-wrong examples weigh more
POSITIVE_REPEAT = 2
MAX_REPEAT_PER_TEXT = 8


def audit_via_decision_service(text: str) -> tuple[str, float] | None:
    url = os.environ.get("DECISION_SERVICE_URL", "").rstrip("/")
    token = os.environ.get("DECISION_SERVICE_TOKEN", "")
    if not url or not token:
        return None
    body = json.dumps({"profile": "voice_action", "text": text}).encode()
    req = urllib.request.Request(url + "/v1/decide", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
    except Exception:
        return None
    choice, conf = data.get("choice"), data.get("confidence")
    if choice not in CHOICE_TO_LABEL or not isinstance(conf, (int, float)):
        return None
    return CHOICE_TO_LABEL[choice], float(conf)


def select_training_examples(records, audits):
    """audits: requestId -> (gold_label, confidence). Returns
    (rows, stats). Ambiguous audits are dropped; follow-up flags are
    counted but never gate learning."""
    rows: list[tuple[str, str]] = []
    stats = {"audited": 0, "ambiguous_dropped": 0, "adopted": 0,
             "negative": 0, "positive": 0, "followup_count": 0}
    per_text: dict[str, int] = {}
    for rec in records:
        if rec.get("followupWithin60s"):
            stats["followup_count"] += 1
        audit = audits.get(rec.get("requestId"))
        if audit is None:
            continue
        stats["audited"] += 1
        gold, conf = audit
        if conf < AUDIT_CONFIDENCE_MIN or gold not in tc.CLASSES:
            stats["ambiguous_dropped"] += 1
            continue
        executed = rec.get("executedAction")
        if executed is not None and executed != gold:
            repeat, kind = NEGATIVE_REPEAT, "negative"
        else:
            repeat, kind = POSITIVE_REPEAT, "positive"
        text = rec.get("text", "")
        allowed = MAX_REPEAT_PER_TEXT - per_text.get(text, 0)
        repeat = max(0, min(repeat, allowed))
        if repeat == 0:
            continue
        per_text[text] = per_text.get(text, 0) + repeat
        rows.extend([(text, gold)] * repeat)
        stats["adopted"] += 1
        stats[kind] += 1
    return rows, stats


def gate(old: tc.Model, new: tc.Model) -> tuple[bool, dict, dict]:
    old_m = tc.evaluate(old, tc.HELDOUT)
    new_m = tc.evaluate(new, tc.HELDOUT)
    passed = (new_m["false_exec"] + new_m["wrong_class_exec"]
              <= old_m["false_exec"] + old_m["wrong_class_exec"]
              and new_m["correct_exec"] >= old_m["correct_exec"])
    return passed, old_m, new_m


def run(records, audits, min_examples: int, apply: bool) -> dict:
    rows, stats = select_training_examples(records, audits)
    report = {"records": len(records), **stats,
              "training_rows": len(rows), "min_examples": min_examples,
              "result": "no_change", "applied": False}
    if stats["adopted"] < min_examples:
        report["reason"] = "not_enough_examples"
        return report
    old = tc.train_model(tc.expand())
    new = tc.train_model(tc.expand() + rows)
    passed, old_m, new_m = gate(old, new)
    report["heldout_old"] = old_m
    report["heldout_new"] = new_m
    if not passed:
        report["result"] = "gate_rejected"
        report["reason"] = "heldout_regression"
        return report
    report["result"] = "gate_passed"
    if apply:
        tc.weights_path().write_text(tc.render_weights(new), encoding="utf-8")
        report["applied"] = True
    return report


def synthetic_demo() -> dict:
    """Offline proof: synthetic records + fixture audits, one full loop."""
    records, audits = [], {}
    phrases = [
        ("5分だけ計っといて", "timer", None),      # abstained, gold timer
        ("10分経ったら知らせて", "timer", None),
        ("7時に目覚ましかけて", "alarm", None),
        ("時刻を教えてください", "time", None),
        ("日付を確認したい", "date", None),
        ("バッテリーあと何パーセント", "battery", None),
        ("明かりをつけてほしい", "flashlight", None),
        ("タイムを測り始めて", "stopwatch", None),
        ("タイマーのおすすめは", "other", "timer"),  # false execution
        ("電池の寿命はどれくらい", "other", "battery"),
        ("何時に起きればいい", "other", "time"),
        ("明後日の天気を教えて", "other", None),
    ]
    for i in range(3):
        for j, (text, gold, executed) in enumerate(phrases):
            rid = f"demo-{i}-{j}"
            records.append({"requestId": rid, "source": "watch", "text": text,
                            "classifierLabel": executed or "other",
                            "confidence": 0.95 if executed else 0.5,
                            "executedAction": executed,
                            "utteredAtEpochMs": 1_700_000_000_000 + i,
                            "followupWithin60s": False})
            audits[rid] = (gold, 0.97)
    # One ambiguous audit must be dropped.
    records.append({"requestId": "demo-amb", "source": "watch",
                    "text": "あれやって", "classifierLabel": "other",
                    "confidence": 0.4, "executedAction": None,
                    "utteredAtEpochMs": 1_700_000_000_000,
                    "followupWithin60s": True})
    audits["demo-amb"] = ("other", 0.55)
    return run(records, audits, min_examples=20, apply=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records")
    ap.add_argument("--state")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min-examples", type=int, default=20)
    ap.add_argument("--synthetic-demo", action="store_true")
    args = ap.parse_args()

    if args.synthetic_demo:
        print(json.dumps(synthetic_demo(), ensure_ascii=False, indent=2))
        return 0
    if not args.records or not args.state:
        ap.error("--records and --state are required (or --synthetic-demo)")

    records = []
    path = Path(args.records)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("requestId") and item.get("text"):
                records.append(item)
    state_path = Path(args.state)
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except ValueError:
            state = {}
    audits = {k: (v[0], v[1]) for k, v in state.get("audits", {}).items()}
    for rec in records:
        if rec["requestId"] in audits:
            continue
        result = audit_via_decision_service(rec["text"])
        if result is not None:
            audits[rec["requestId"]] = result
    report = run(records, audits, args.min_examples, args.apply)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(
        {"audits": {k: list(v) for k, v in audits.items()},
         "last_report": report}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
