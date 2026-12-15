# Proposal

## Why

Codex の検証の `run` の段は herder の子の端末（`cx-…`）で動いている。ただ、この端末は状態を報告しない「ただのプログラム」なので、herdr のアプリでは汎用の印になる。そのため、Codex が動いているのか終わったのかを、印やタブ、space の状態から読み取れない。herdr はエージェント自身の OSC 7501 の報告を優先して印と状態を決める。これは 2026-12-15 の試しで確かめた。報告を出せば、設定を変えずに見分けられるようになる。

## What Changes

- `run` の段は、herder の端末の中で動いているときに限り、その端末へ状態の報告（OSC 7501）を出す。
  - 対象の段は、実装の検証と仕様の検証の両方。
  - Codex を起こす直前に `working`（`app=codex`）を出す。
  - 成功して終わったら `done`、失敗・止められた・前提で止まったら `error` を出す。
- herder の外（`HC_TERMINAL_ID` が無い、または stderr が端末でない）では何も出さない。今までの動きと出力は変わらない。
- Codex の出力に混じった OSC 7501 は、これまでどおり画面に流す前に取り除く。端末の状態を決めるのは `run` の段の報告だけとする。
- README に、herdr のアプリでの見え方を短く足す。
- herdr の設定（`programs.json` など）や、他の repo、tato の設定は変えない。

## Capabilities

### New Capabilities

（なし）

### Modified Capabilities

- `codex-review-herder`: herder の端末で動く `run` の段が、Codex の状態を herder に報告するという要件を足す。

## Impact

- `openspec-review/scripts/codex_review.py`（`run` の段）とそのテスト。
- `openspec-review/README.md`。プラグインの版を 0.4.0 に上げる（`plugin.json` と marketplace の項目）。
- 送る先は herder の端末だけ。外への送信や課金は増えない。Codex に送る中身も変わらない。
