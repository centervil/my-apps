#!/usr/bin/env python3
"""Train the on-phone small classifier (char n-gram logistic regression).

Stdlib only. Training data is synthetic Japanese phrases defined below;
no real utterances or personal data. Held-out phrases (different templates)
measure accuracy / abstention / false execution per threshold.

Outputs:
  - core/.../SmallClassifierWeights.kt (generated weights)
  - prints measurement table used in docs/issues/343/design.md

Regenerate:
  python3 tools/classifier/train_classifier.py
"""
from __future__ import annotations

import math
import random
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

CLASSES = ["timer", "alarm", "stopwatch", "time", "date", "battery", "flashlight", "other"]

# ---------------------------------------------------------------- training
# Templates with {n} duration, {h} hour, {m} minute slots.
TRAIN_TEMPLATES: dict[str, list[str]] = {
    "timer": [
        "{n}分タイマー", "{n}分タイマーかけて", "タイマー{n}分", "{n}分のタイマーかけて",
        "{n}分後に鳴らして", "{n}分たったら鳴らして", "{n}分計って", "{n}分測って",
        "{n}分後に教えて", "{n}秒タイマー", "{n}分タイマーをセットして", "タイマーを{n}分にセット",
        "{n}分後に起こして", "{n}分タイマーお願い", "{n}分で鳴るタイマー",
    ],
    "alarm": [
        "{h}時にアラームかけて", "{h}時{m}分にアラーム", "アラーム{h}時", "{h}時に起こして",
        "{h}時{m}分に起こして", "目覚まし{h}時", "{h}時のアラームセットして", "アラームを{h}時{m}分に",
        "{h}時{m}分アラームかけて", "明日の{h}時に起こして", "{h}時に鳴らして",
    ],
    "stopwatch": [
        "ストップウォッチ開始", "ストップウォッチで計って", "タイム計って", "計測開始",
        "計測止めて", "ストップウォッチ止めて", "ストップウォッチ再開", "ストップウォッチリセット",
        "経過時間教えて", "ストップウォッチ何秒", "計測スタート", "タイム止めて",
        "ストップウォッチスタートして", "計測を止めて", "ラップタイム教えて",
    ],
    "time": [
        "今何時", "今何時ですか", "時刻教えて", "現在時刻", "何時何分", "今何分",
        "時刻確認", "今の時間教えて", "何時", "いま何時ごろ",
    ],
    "date": [
        "今日は何日", "今日は何曜日", "何月何日", "今日の日付", "日付教えて",
        "何曜日", "今日って何日", "きょう何曜日",
    ],
    "battery": [
        "電池残量", "バッテリー残りどれくらい", "充電何パーセント", "電池あとどれくらい",
        "バッテリー何パーセント", "充電残量教えて", "電池残り確認", "バッテリ残量",
    ],
    "flashlight": [
        "ライトつけて", "ライト点けて", "明かりつけて", "懐中電灯つけて", "画面明るくして",
        "画面を白くして", "ライトオン", "明かりを点けて",
    ],
    "other": [
        "明日の天気は", "今日のニュース教えて", "買い物リストに追加して", "メールを確認して",
        "電車の時刻を調べて", "明日の予定は何", "この曲の名前は", "翻訳して",
        "会議の資料を要約して", "近くのコンビニはどこ", "今日の気温は", "レシピを教えて",
        "タイマーの使い方を教えて", "アラームの音を変えたい", "電池交換の方法は",
        "部屋の電気をつけて", "スマホの電池残量は", "イヤホンの充電残量",
        "3分後に会議が始まる", "映画は何分ある", "この動画の長さは", "何時に電車が来る",
        "明日の何時に出発する", "今日は忙しい", "ありがとう", "おはよう",
        "ストップウォッチの使い方", "ライトの電池を交換したい", "時刻の読み方を教えて",
        "電池の寿命は", "バッテリーの劣化を調べたい", "ストップウォッチアプリを探して",
        "タイマーアプリのおすすめ", "アラーム音を変えたい", "ライトの明るさはどれくらい",
        "何時に起きれば間に合う", "今何時ごろ着く予定", "充電が遅い理由は",
        "懐中電灯を買いたい", "時刻表示の設定方法", "日付の書き方を教えて",
        "計測データの分析をして", "タイマーを買いに行きたい", "目覚まし時計のおすすめ",
        "電池残量の表示方法", "明かりの色を変えたい", "何分で着くか教えて",
    ],
}

# Held-out: paraphrases not in training templates + tricky negatives.
HELDOUT: list[tuple[str, str]] = [
    ("5分だけ計っといて", "timer"), ("10分経ったら知らせて", "timer"),
    ("タイマー3分でお願い", "timer"), ("90秒後に鳴らして", "timer"),
    ("7時に目覚ましかけて", "alarm"), ("6時半に起こしてほしい", "alarm"),
    ("アラームを8時にセット", "alarm"),
    ("タイムを測り始めて", "stopwatch"), ("計測を再開して", "stopwatch"),
    ("ストップウォッチの経過は", "stopwatch"),
    ("いま何時何分", "time"), ("時刻を教えてください", "time"),
    ("今日って何曜日だっけ", "date"), ("日付を確認したい", "date"),
    ("バッテリーあと何パーセント", "battery"), ("充電の残りは", "battery"),
    ("明かりをつけてほしい", "flashlight"), ("ライトを点灯して", "flashlight"),
    ("明後日の天気を教えて", "other"), ("タイマーのおすすめは", "other"),
    ("電池の寿命はどれくらい", "other"), ("リビングの照明をつけて", "other"),
    ("何時に起きればいい", "other"), ("3分でできる料理は", "other"),
    ("ストップウォッチアプリの比較", "other"), ("今何時ごろに着く", "other"),
    ("充電器を買いたい", "other"), ("アラーム音のおすすめ", "other"),
]

NUMBERS = ["1", "2", "3", "5", "10", "15", "30", "45", "90"]
HOURS = ["5", "6", "7", "8", "9", "12", "21", "22"]
MINUTES = ["0", "15", "30", "45"]


def expand() -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    rng = random.Random(343)
    for cls, templates in TRAIN_TEMPLATES.items():
        for t in templates:
            variants = [t]
            if "{n}" in t:
                variants = [t.replace("{n}", n) for n in rng.sample(NUMBERS, 4)]
            elif "{h}" in t:
                variants = [
                    t.replace("{h}", h).replace("{m}", m)
                    for h, m in zip(rng.sample(HOURS, 3), rng.sample(MINUTES, 3))
                ]
            for v in variants:
                rows.append((v, cls))
                rows.append((v + "ください" if not v.endswith("て") else v, cls))
    return rows


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"[\s、。,.!！?？]+", "", t)
    t = re.sub(r"[0-9]+", "#", t)
    return t


def features(text: str) -> list[str]:
    t = "^" + normalize(text) + "$"
    feats: list[str] = []
    for n in (2, 3):
        for i in range(len(t) - n + 1):
            feats.append(t[i : i + n])
    return feats



class Model:
    """Trained char n-gram logistic regression (in-memory)."""

    def __init__(self, vocab, weights, bias):
        self.vocab = vocab
        self.index = {f: i for i, f in enumerate(vocab)}
        self.weights = weights
        self.bias = bias

    def predict(self, text: str) -> tuple[str, float]:
        c = Counter(f for f in features(text) if f in self.index)
        vec = [(self.index[f], float(v)) for f, v in c.items()]
        scores = [self.bias[ci] + sum(self.weights[ci][i] * v for i, v in vec)
                  for ci in range(len(CLASSES))]
        mx = max(scores)
        exps = [math.exp(x - mx) for x in scores]
        total = sum(exps)
        probs = [e / total for e in exps]
        best = max(range(len(CLASSES)), key=lambda i: probs[i])
        return CLASSES[best], probs[best]


def train_model(train: list[tuple[str, str]]) -> Model:
    rows = list(train)
    counts: Counter[str] = Counter()
    for text, _ in rows:
        counts.update(set(features(text)))
    vocab = sorted(f for f, c in counts.items() if c >= 2)
    index = {f: i for i, f in enumerate(vocab)}
    dim = len(vocab)

    def vector(text: str) -> list[tuple[int, float]]:
        c = Counter(f for f in features(text) if f in index)
        return [(index[f], float(v)) for f, v in c.items()]

    weights = [[0.0] * dim for _ in CLASSES]
    bias = [0.0] * len(CLASSES)
    class_index = {c: i for i, c in enumerate(CLASSES)}
    rng = random.Random(42)
    lr, epochs, l2 = 0.5, 300, 1e-4
    for _epoch in range(epochs):
        rng.shuffle(rows)
        for text, cls in rows:
            vec = vector(text)
            scores = [bias[ci] + sum(weights[ci][i] * v for i, v in vec)
                      for ci in range(len(CLASSES))]
            mx = max(scores)
            exps = [math.exp(x - mx) for x in scores]
            total = sum(exps)
            probs = [e / total for e in exps]
            gold = class_index[cls]
            for ci in range(len(CLASSES)):
                grad = probs[ci] - (1.0 if ci == gold else 0.0)
                bias[ci] -= lr * grad
                w = weights[ci]
                for i, v in vec:
                    w[i] -= lr * (grad * v + l2 * w[i])
    return Model(vocab, weights, bias)


def evaluate(model: Model, rows: list[tuple[str, str]],
             threshold: float = 0.90) -> dict[str, int]:
    """Execution-oriented counts at the production threshold."""
    correct = abstain = false_exec = wrong = 0
    for text, gold in rows:
        pred, conf = model.predict(text)
        if pred == "other" or conf < threshold:
            abstain += 1
        elif gold == "other":
            false_exec += 1
        elif pred == gold:
            correct += 1
        else:
            wrong += 1
    return {"correct_exec": correct, "abstain": abstain,
            "false_exec": false_exec, "wrong_class_exec": wrong,
            "total": len(rows)}


def weights_path() -> Path:
    return Path(__file__).resolve().parents[2] / (
        "core/src/main/kotlin/io/github/centervil/watchassistant/core/"
        "SmallClassifierWeights.kt")


def render_weights(model: Model) -> str:
    vocab, weights, bias = model.vocab, model.weights, model.bias
    index = model.index
    entries = []
    for f in vocab:
        i = index[f]
        ws = [weights[ci][i] for ci in range(len(CLASSES))]
        if all(abs(w) < 1e-4 for w in ws):
            continue
        entries.append(f + "\t" + " ".join(f"{w:.5f}" for w in ws))
    chunks = []
    current: list[str] = []
    size = 0
    for entry in entries:
        if size + len(entry) > 24000 and current:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(entry)
        size += len(entry) + 1
    if current:
        chunks.append("\n".join(current))
    lines = [
        "package io.github.centervil.watchassistant.core",
        "",
        "// Generated by tools/classifier/train_classifier.py — do not edit by hand.",
        "// Char 2-3 gram logistic regression over synthetic Japanese phrases.",
        "// Weights are tab-separated lines (feature, per-class weights) in",
        "// chunked raw strings, parsed lazily on first use.",
        "internal object SmallClassifierWeights {",
        "    val classes: List<String> = listOf(" + ", ".join(f'"{c}"' for c in CLASSES) + ")",
        "    val bias: DoubleArray = doubleArrayOf(" + ", ".join(f"{b:.6f}" for b in bias) + ")",
        "",
        "    val featureWeights: Map<String, DoubleArray> by lazy {",
        "        val map = HashMap<String, DoubleArray>()",
        "        for (chunk in CHUNKS) {",
        "            for (line in chunk.lineSequence()) {",
        "                if (line.isEmpty()) continue",
        "                val tab = line.indexOf('\\t')",
        "                val feature = line.substring(0, tab)",
        "                val values = line.substring(tab + 1).split(' ')",
        "                map[feature] = DoubleArray(values.size) { values[it].toDouble() }",
        "            }",
        "        }",
        "        map",
        "    }",
        "",
        "    private val CHUNKS: List<String> = listOf(",
    ]
    for chunk in chunks:
        lines.append('        """' + chunk + '""",')
    lines.append("    )")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> int:
    train = expand()
    model = train_model(train)
    print(f"train={len(train)} vocab={len(model.vocab)}")
    print("\nheld-out measurement (execute = non-other class at/above threshold):")
    print("threshold  correct_exec  abstain  false_exec  wrong_class_exec")
    for threshold in (0.70, 0.80, 0.85, 0.90, 0.95):
        m = evaluate(model, HELDOUT, threshold)
        print(f"{threshold:.2f}       {m['correct_exec']:2d}/{len(HELDOUT)}        "
              f"{m['abstain']:2d}       {m['false_exec']}           {m['wrong_class_exec']}")
    print("\nheld-out detail:")
    for text, gold in HELDOUT:
        pred, conf = model.predict(text)
        mark = "OK " if pred == gold else "NG "
        print(f"{mark} gold={gold:10s} pred={pred:10s} conf={conf:.3f} {text}")
    out = weights_path()
    out.write_text(render_weights(model), encoding="utf-8")
    print(f"\nwrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
