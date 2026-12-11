## Why

notify-cli での試しでは、Codex の指摘 20 件の多くが、仕様の時点で決まっていなかったこと（何を表示してよいか、実行時と同じ解釈で検査するか）に根があり、実装の後に 3 回の手戻りになった。一方で、実用上の価値の低い指摘（65 文字以上の名前、600 段の入れ子の YAML）にも直す手間をかけた。仕様の段階で「足りない」と「作りすぎ」の両方を別のモデルに突かせれば、手戻りを減らし、直す範囲を先に人が決められる。

## What Changes

- openspec-review プラグインに、任意の「仕様の検証」の段を足す。propose の後・apply の前に使う想定。
- Codex は変更の proposal / specs / design / tasks を読み、関連する既存の spec とコードは参照として読む。テストやコードは動かさない（読み取り専用のサンドボックス）。
- 指摘は 2 方向: **足りない**（漏れているシナリオ・曖昧な言葉・矛盾・テストできない要件）と **作りすぎ**（proposal の Why に結びつかない要件・範囲の広げすぎ）。指摘ごとに、該当する Why の文（無ければ無いこと）と、成果物からの引用を書かせる。
- 回数は既定で 1 回。実装の検証（既存の round）とは別に数える。
- Claude は指摘を成果物と照らして確かめ、「反映する案」「退ける」「人が決める」に分けて記録する。範囲を広げる・狭める判断（作りすぎの指摘と、要件を足す指摘）は人に上げる。成果物を直すのは人が決めた後。
- 許可リスト、`openspec validate --strict` の関門、使い捨ての写し、読み取り禁止、Codex が無いときの案内は、実装の検証と同じものを使う。

## Capabilities

### New Capabilities

- `openspec-codex-spec-review`: OpenSpec の変更の計画（proposal / specs / design / tasks）を、実装の前に Codex が「足りない」と「作りすぎ」の両面から検証し、範囲の判断を人に渡すまでの振る舞い。

### Modified Capabilities

（なし。実装の検証 `openspec-codex-review` の要件は変えない。仕様の検証の記録は実装の検証の回数に数えない）

## Impact

- `openspec-review/scripts/codex_review.py`: `prepare` / `run` に段の指定を足す。
- `openspec-review/prompts/`・`openspec-review/schemas/`: 仕様の検証用のプロンプトと答えの形を足す。
- `openspec-review/skills/`: 仕様の検証の手順（スキル）を足す。README を更新し、プラグインの version を上げる。
- 対象の repo には、変更のフォルダの中に記録（`codex-review/spec-round-1.json` と `codex-review.md` の節）が増えるだけ。
