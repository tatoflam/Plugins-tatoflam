# Spec Delta

## ADDED Requirements

### Requirement: The run reports Codex status to herder
`run` の段は、herder の端末の中で動いているとき（`HC_TERMINAL_ID` が設定されていて、エラー出力が端末であるとき）は、herder の状態の報告（OSC 7501）を出さなければならない（SHALL）。

- Codex を起こす前に、状態 `working` とアプリ名 `codex` を報告しなければならない（MUST）。
- 終わるときは、Codex が答えを返し記録まで済んだなら `done` を報告しなければならない（MUST）。
- Codex の失敗、時間切れ、外から止められた、前提で止まった、のどれかで終わったときは `error` を報告しなければならない（MUST）。

herder の外で動いているときは、状態の報告を出してはならない（MUST NOT）。報告を出すことで、標準出力の 1 行の JSON、結果のファイル、ログのファイルの中身が変わってはならない（MUST NOT）。

#### Scenario: Working while Codex runs
- **WHEN** herder の子の端末で仕様の検証の `run` が Codex を起こす
- **THEN** `hc get` でその端末を見ると、状態は `working`、アプリ名は `codex` になっている

#### Scenario: Done after a successful run
- **WHEN** その `run` が成功して終わる
- **THEN** 端末が最後に報告した状態は `done` で、結果のファイルは報告を出さないときと同じ中身になる

#### Scenario: Error after a failed or stopped run
- **WHEN** Codex が時間の上限を超える、`hc kill` で止められる、または検証が前提で止まる
- **THEN** 端末が最後に報告した状態は `error` になる

#### Scenario: No report outside herder
- **WHEN** `HC_TERMINAL_ID` が無い、またはエラー出力が端末でない（パイプやファイルへの書き出しなど）
- **THEN** OSC 7501 の文字列はどこにも出ず、出力は今までと 1 バイトも変わらない

### Requirement: Only the run itself sets the herder status
端末の状態は `run` の段の報告だけで決まらなければならない（SHALL）。Codex の出力に OSC 7501 などの制御の列が含まれていても、画面に流す前に取り除かなければならない（MUST）。Codex が端末の状態や印を変えられてはならない（MUST NOT）。

#### Scenario: Codex output tries to set status
- **WHEN** Codex の出力に `ESC ] 7501 ; state=done … BEL` が含まれる
- **THEN** その列は画面に流れず、端末の状態は `run` の段が報告した `working` のまま変わらない（ログのファイルには元の出力が残る）
