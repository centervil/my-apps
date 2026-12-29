#!/usr/bin/env python3
"""Build the sidebar-chat context file from canonical sources.

The output (~/.config/unified-pwa/context.md on the OCI host) is a generated
artifact: never edit it by hand. Regenerate it whenever the canonical sources
change; the server detects the hash change and starts a fresh chat session
with the new context injected.

Sources:
- deploy/context-preferences.md (distilled user preferences, in this repo)
- my-environment docs/agent-ops/ (shared agent rules, SSOT)
- the app description constant below
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

APP_DESCRIPTION = """# このアプリについて（統合アプリPWA、my-apps #276）

- あなたは統合アプリPWAのサイドバーに常駐するエージェント。本人がコンテンツ（マンガ等）や
  状況画面を見ながら話しかける相手であり、アプリ自体をその場で直せることが存在理由。
- リポジトリは my-apps、アプリ本体は apps/unified-pwa/（server.py＝Python標準ライブラリのみ、
  public/index.html＝単一ファイルUI、tests/＝unittest）。
- 画面は4つ：朝の俯瞰（夜中の進捗→今日の判断）／今日読むもの／判断・対応待ち／運用状況。
  サイドバーは常時表示（状態ストリップ＋会話）。スマホは同機能・レイアウト違い。
- データの正本はアプリの外：対応待ち台帳（waiting.json）、my-life projects/dashboard/status.json、
  マンガの data/manga.json。このアプリは表示とチェックと会話だけを持ち、新しい正本を作らない。
- 修正指示を受けたら：apps/unified-pwa を直接編集し、テスト
  （python3 -m unittest discover -s apps/unified-pwa/tests）を回し、pass したら commit して push する。
  静的ファイルは配信ディレクトリから直接読まれるため、編集は即座に画面へ反映される。
  サーバー（server.py）の変更は再起動が要るため、その旨を本人へ伝える。
- 大きな変更・お金・第三者・戻しにくい作業は、実行前に本人へ確認する。
- 返答は簡潔に。結論を先に、根拠と次の一手を添える。
"""

AGENT_OPS_FILES = ("README.md", "ui-ux-reference-policy.md", "github-actions-policy.md")


def build_context(agent_ops_dir: Path, preferences_path: Path) -> str:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    parts = [
        "# サイドバーチャット文脈（生成物・手書き編集禁止）\n",
        f"生成日時: {now}\n生成元: deploy/context-preferences.md + {agent_ops_dir} + アプリ説明\n",
        "再生成は deploy/build-context.py。内容を変えたい場合は生成元を直すこと。\n",
    ]
    if preferences_path.is_file():
        parts.append("\n---\n\n" + preferences_path.read_text(encoding="utf-8"))
    else:
        print(f"warning: preferences not found: {preferences_path}", file=sys.stderr)
    for name in AGENT_OPS_FILES:
        path = agent_ops_dir / name
        if path.is_file():
            parts.append(f"\n---\n\n# 共通ルール正本: docs/agent-ops/{name}\n\n")
            parts.append(path.read_text(encoding="utf-8"))
        else:
            print(f"warning: agent-ops file not found: {path}", file=sys.stderr)
    parts.append("\n---\n\n" + APP_DESCRIPTION)
    return "".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-ops-dir", required=True, type=Path)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("~/.config/unified-pwa/context.md").expanduser(),
    )
    parser.add_argument(
        "--preferences",
        type=Path,
        default=Path(__file__).resolve().parent / "context-preferences.md",
    )
    args = parser.parse_args()

    text = build_context(args.agent_ops_dir.expanduser(), args.preferences.expanduser())
    out = args.out.expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, out)
    print(f"[build-context] wrote {out} ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
