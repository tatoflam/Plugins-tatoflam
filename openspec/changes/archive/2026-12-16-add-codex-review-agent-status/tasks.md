# Tasks

## 1. 状態の報告

- [x] 1.1 `codex_review.py` に、`HC_TERMINAL_ID` があり、かつエラー出力が TTY のときだけ、`ESC]7501;state=<s>:app=codex BEL` をエラー出力に書いて flush する関数を足す。`<s>` は working / done / error に限る。
- [x] 1.2 `cmd_run` で、前提の確かめがすべて通ったあと、Codex を起こす直前に working を出す。
- [x] 1.3 `main` の `run` で、`result.json` を書いたあとに、終了コード 0 なら done、それ以外なら error を出す。思わぬ例外で抜けるときも error を出す（`try/finally`）。

## 2. テスト

- [x] 2.1 herder の外（`HC_TERMINAL_ID` が無い場合と、エラー出力がパイプの場合）では OSC 7501 が出ず、標準出力・`result.json`・ログが今までと同じであることを確かめる。
- [x] 2.2 疑似 TTY と `HC_TERMINAL_ID` を与え、偽の codex で次を確かめる。
  - 成功したら working のあとに done が出る。
  - 失敗・時間切れ・SIGTERM のときは error が出る。
  - 前提で止まったときは working が出ずに error だけが出る。
- [x] 2.3 偽の codex が `ESC]7501;state=done…BEL` を出しても画面に流れず、ログのファイルには残ることを確かめる。
- [x] 2.4 テストをすべて通し、ruff check を通す。

## 3. 文書と版

- [x] 3.1 README の「herder で見る」の節に、herdr のアプリで Codex の印と working / done / error の状態が出ること、herder の外では何も出ないことを足す。
- [x] 3.2 `plugin.json` と marketplace の openspec-review の項目を 0.4.0 に上げる。

## 4. 実地の確かめ

- [x] 4.1 `hc run` で `run` を偽の codex で起こし、`hc get` の `status` が `{working, app: codex}` から done（失敗させた場合は error）に変わることを確かめる。課金はない。
- [x] 4.2 tato に herdr のアプリの画面で、Codex の印とタブの状態を見てもらう。（2026-12-16、試しの端末 `cx-demo` で tato が画面に出るのを確認）

## Workflow follow-up

- 次に本物の Codex の検証を回すとき、印が出ることをあわせて見る。
- archive する。
