# codex-review-herder Specification

## Purpose

Codex の検証（実装の検証・仕様の検証）の実行を herder の端末として見えるようにし、誰がどの変更を見ているかを herder の一覧から追えるようにする。あわせて、その端末からの結果の受け取りと、止められたときの後始末を定める。

## Requirements

### Requirement: Codex runs in its own herder terminal when herder is available
Claude が herder の端末の中で動いているとき（`hc` が実行でき、`HC_TERMINAL_ID` が設定されているとき）、Codex の検証の `run` の段は、Claude の端末の子として、herder の別の端末で動かさなければならない（SHALL）。その端末の名前とラベルから、役割（codex-review）、段（code / spec）、変更名、回が分からなければならない（MUST）。名前は herder の決まり（英小文字・数字・`-`・`_` で 32 文字まで）に合わせ、長い変更名は切り詰めてよい。変更名はラベルに完全な形で残さなければならない（MUST）。親の端末が herdr のアプリの space に属しているときは、子の端末も同じ space に置き、アプリのウィンドウから見えるようにしなければならない（SHALL）。

#### Scenario: Spec review appears in the herder list
- **WHEN** herder の中の Claude が変更 `add-foo` の仕様の検証の 1 回目を始める
- **THEN** `hc ls` に Claude の端末を親とする新しい端末が出て、その名前またはラベルから codex-review・spec・`add-foo`・1 回目が読み取れる

#### Scenario: Same herdr space as the parent
- **WHEN** 親の Claude の端末に `herdr.space` のラベルがある
- **THEN** Codex の端末にも同じ `herdr.space` と、段と回の分かる `herdr.tab` が付く

#### Scenario: Long change name
- **WHEN** 変更名が 32 文字を超える
- **THEN** 端末の名前は 32 文字以内に切り詰められ、ラベル `change` には完全な変更名が入る

#### Scenario: Herder is not available
- **WHEN** `hc` が見つからない、または `HC_TERMINAL_ID` が設定されていない
- **THEN** `run` の段は今までどおり Claude の裏で直接動き、検証の結果は herder を使ったときと同じになる

### Requirement: Codex progress is visible on the terminal and kept in the log
`run` の段は、Codex の出力をその端末の画面に流し、同じ内容をログのファイルにも書かなければならない（SHALL）。Codex の出力をログのファイルにだけ書いて画面を空のままにしてはならない（MUST NOT）。

#### Scenario: Watching a running review
- **WHEN** 検証の途中で tato が `hc read` か `hc attach` でその端末を見る
- **THEN** Codex がその時点までに出した出力が画面に見える

#### Scenario: Log file is still written
- **WHEN** 検証が終わる
- **THEN** ログのファイルには画面に出たものと同じ Codex の出力が残っている

### Requirement: The run result is written to a file
`run` の段は、成功・失敗・前提での停止のどれで終わっても、標準出力に出すのと同じ 1 行の JSON を、決まった場所のファイルにも書かなければならない（SHALL）。Claude は herder の端末で動かしたとき、画面の文字ではなくそのファイルから結果を読まなければならない（MUST）。そのファイルは片付け（cleanup）まで残らなければならない（MUST）。

#### Scenario: Successful run
- **WHEN** herder の端末で動かした `run` が成功して終わる
- **THEN** 結果のファイルに、回・verdict・件数・保存先を持つ JSON が書かれ、Claude はそれを読んで次の段に進む

#### Scenario: Codex failure
- **WHEN** Codex が時間の上限を超える、または答えの形が崩れる
- **THEN** 結果のファイルに `codex_failed` の JSON が書かれ、失敗は今までどおり数えられる

### Requirement: Stopping the terminal does not leave Codex running
`run` の段が外から止められたとき（端末が `hc kill` で止められた、親の Claude の端末が終わったなど、終了のシグナルを受けたとき）は、Codex のプロセスを残してはならない（MUST NOT）。止められた実行は失敗として数え、結果のファイルにその旨を書かなければならない（SHALL）。

#### Scenario: Terminal killed during a review
- **WHEN** 検証の途中で `hc kill` によってその端末が止められる
- **THEN** Codex のプロセスは残らず、その回の失敗が 1 回数えられ、結果のファイルに止められたことが書かれる

### Requirement: Guards and records are unchanged
herder の端末で動かすときも、許可リスト、`openspec validate --strict` の関門、使い捨ての写し、読み取り禁止、回数の上限、保存される記録の形は、herder を使わないときと同じでなければならない（SHALL）。Codex の指摘を確かめ・直し・記録する作業は、Claude の端末で行わなければならない（MUST）。

#### Scenario: Same guards on herder
- **WHEN** 許可リストに無い repo で、herder の端末から `run` を動かす
- **THEN** herder を使わないときと同じく Codex を呼ばずに止まり、結果のファイルに `refused` の JSON が書かれる
