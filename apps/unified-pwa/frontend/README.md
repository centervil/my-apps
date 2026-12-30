# Museホーム フロントエンド

React + Vite + TypeScript + Material UI（Issue #289）。
既存API（`/api/state`、`/api/chat`、`/api/context`、操作ログ・画面状態等）は
据え置きで、フロントだけを置き換えたもの。

## 画面

| 画面 | 型（お手本） | 実装 |
| --- | --- | --- |
| 今日 | Today型（Things / Todoist） | `src/screens/TodayScreen.tsx` |
| 本棚 | ライブラリ型（Kindle / Apple Books） | `src/screens/BookshelfScreen.tsx` |
| 要対応 | インボックス型（Linear / Gmail） | `src/screens/WaitingScreen.tsx` |
| 状態 | ステータスページ型 | `src/screens/StatusScreen.tsx` |

部品は Material UI の1デザインシステムに統一する（自前部品を増やさない）。
サイドバー会話は `src/components/ChatPanel.tsx`、操作ログ・画面状態の送信は
`src/activity.ts`（項目には `data-screen-title` を付け、画面状態の
「見えている項目」として拾われる）。

## 開発・ビルド

```bash
npm ci
npm test          # vitest
npm run build     # tsc + vite build（出力先は ../public）
```

本番反映は `../deploy/build-frontend.sh`（版刻印＋原子的な差し替え）。
即時修正の運用は `../deploy/README.md` が正本。
Node.js は `^20.19.0 || >=22.12.0`。
