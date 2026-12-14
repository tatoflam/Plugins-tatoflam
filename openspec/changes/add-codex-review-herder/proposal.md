## Why

Codex の検証は、Claude とは文脈を共有しない別のエージェントが点検する形になっている。それなのに今は、Claude のペインの裏で `codex exec` の子プロセスとして動いている。herder（`hc ls`）にはその Claude の端末しか出ず、Codex がいつ・どの変更を・どの段で見ているかが外から分からない。tato は複数のエージェントを herder で並べて見ているので、Codex も 1 つの端末として出し、「誰が何をやっているか」を同じ画面で追えるようにしたい。

## What Changes

- Claude が herder の端末の中で動いているとき（`hc` があり、`HC_TERMINAL_ID` が設定されているとき）は、実装の検証・仕様の検証の `run` の段を、herder の別の端末として起こす。名前とラベルで、役割（codex-review）、段（code / spec）、変更名、回が分かるようにする。
- その端末の画面に Codex の進み具合が流れるようにする。今はログのファイルにだけ書いている出力を、画面にも出す。ログのファイルは今までどおり残す。
- `run` の結果（成功・失敗とも）を、画面の文字ではなく決まった場所のファイルにも書く。Claude はそのファイルから結果を読む。
- その端末が外から止められたとき（`hc kill`、親の Claude が終わったとき）も、Codex のプロセスが残らないようにする。止まった実行は失敗として数える。
- herder が無いときは、今のやり方（裏で直接 `run` を走らせる）のまま動く。
- 許可リスト、`openspec validate --strict` の関門、使い捨ての写し、読み取り禁止、回数の上限は変えない。Claude が指摘を確かめる作業は、今までどおり Claude のペインで行う。

## Capabilities

### New Capabilities

- `codex-review-herder`: Codex の検証（実装の検証・仕様の検証）の実行を herder の端末として見えるようにし、その端末から結果を受け取り、止められたときに後始末をする振る舞い。

### Modified Capabilities

（なし。`openspec-codex-review` の要件（関門・写し・回数・記録）は変えない。実行の場所と見え方だけを足す）

## Impact

- `openspec-review/scripts/codex_review.py`: `run` に、出力を画面にも出す動き、結果のファイル、止められたときの後始末を足す。
- `openspec-review/skills/openspec-codex-review/SKILL.md`・`openspec-codex-spec-review/SKILL.md`: `run` の段に herder で起こす手順を足す。
- `openspec-review/README.md`、プラグインの version（0.3.0）。
- 依存は増えない。herder は任意で、無い環境の動きは変わらない。
