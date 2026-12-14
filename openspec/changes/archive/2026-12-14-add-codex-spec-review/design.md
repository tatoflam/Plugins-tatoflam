## Context

実装の検証は `codex_review.py` の `prepare` → `run` → `cleanup` と、`adversarial-review.md` のプロンプト・`findings.schema.json` の形で動いている（`openspec/specs/openspec-codex-review/spec.md`）。許可リスト・validate の関門・写し・読み取り禁止・失敗の記録はそのまま使える。違うのは、動かさないこと、見る対象、答えの形、回数の数え方。

## Goals / Non-Goals

**Goals:**
- 今のヘルパーとスキルの作りに、段の指定を 1 つ足すだけで済ませる。
- 「作りすぎ」の指摘を、Why との対応つきで人が判断できる形にする。

**Non-Goals:**
- Codex に成果物を書き換えさせること。
- 仕様の検証を apply の必須の関門にすること。
- OpenSpec 本体や、生成された `openspec-*` スキルを変えること。

## Decisions

- **D1 段は `--phase spec|code`（既定 code）で `prepare` / `run` に足す。** 別のスクリプトにすると、許可リストや写しの処理が二重になる。サブコマンドを増やすより、既存の呼び方を保てる。
- **D2 写しは実装の検証と同じ作り方（単独の clone + 作業中の差分 + 追跡外のファイル）。差分が空でも止めない。** 仕様の検証は commit 前の計画を見るのが普通で、base との差分は要らない。既存の spec とコードを参照として読めるよう、repo 全体の写しを渡す。
- **D3 Codex は `--sandbox read-only` で動かし、読み取り禁止のプロファイルは同じものを使う。** 依存の導入も要らない。`--sandbox read-only` と `default_permissions` の併用は、実装の検証での `workspace-write` との併用（0.175.0 で動作）と同じ仕組みだが、4.1 で動くことを確かめた。プロファイルの `extends` は `:read-only` にする。
- **D4 答えの形は `spec-findings.schema.json` を別に持つ。** 実装の検証の形（`repro`・`commands_run` が必須）とは中身が違うため。各指摘: `id`、`direction`（missing / over-scope）、`category`（missing-scenario / ambiguity / contradiction / untestable / unjustified / scope-creep / other）、`severity`（critical / major / minor）、`artifact`（proposal / specs / design / tasks）、`location`（ファイルと見出し）、`quote`（成果物からの引用、空でない）、`why_link`（対応する Why の文、無ければ `null`）、`claim`、`suggestion`、`confidence`。最上位は `verdict`（`ready` / `revise`）、`summary`、`files_read`。
- **D5 回数は `codex-review/spec-round-<n>.json` で数え、失敗は `spec-failures.jsonl` に分ける。** 実装の検証の `round-*.json` の数え方に触らない。既定の上限は 1、`--max-rounds` で上げられる。prepare と run はそれぞれ上限を確かめるので、上げるときは両方に同じ値を付ける（SKILL の両方の書き方に入れる）。
- **D6 プロンプトは「足りない」と「作りすぎ」を同じ重みで探させる。** 敵対的なレビュアーは要件を足す方向に偏るため、次を明記する: 新しい要件を提案するときは Why のどの文に結びつくかを書く。結びつかない要件は提案しない（`missing` にしない）。`over-scope` は、計画に既に書かれていて引用できるものだけに使う。事業上の価値は判断せず、Why との対応だけを見る。
- **D7 Claude の仕分けと記録。** まず引用と `why_link` が成果物と合うかを確かめ、合わないものは方向にかかわらず退ける。残ったものを 3 つに分け、`over-scope` と要件を足す `missing` は必ず「人が決める」。成果物を直すのは、人が指摘ごとに決めた後だけ（案を示しただけでは直さない）。`codex-review.md` に `## Spec review` の節を作り、実装の検証の節と並べる。人が決めた後の成果物の直しは `openspec-update-change` の流れで行う。
- **D8 スキルは別に `openspec-codex-spec-review` を足す。** 実装の検証のスキルと手順（依存の導入・再現・回帰テスト）が大きく違うため、1 つのスキルに分岐を詰め込まない。
- **D9 時間の上限の既定は `run --phase spec` で 600 秒。** 動かさないので実装の検証（900 秒）より短くてよい。
- **D10 仕様の検証の判定はヘルパーが計算し直す。** 指摘に critical か major があれば `revise`、無ければ `ready`。Codex の判定と違えば結果に `codex_verdict` を足す。答えを弾くと回とお金を無駄にするので、弾かずに直す。保存する JSON は Codex の答えのまま。
- **D11 写しの出どころを照らす。** `prepare` は写しの親に `origin.json`（repo のパス・変更名・段・回）を書き、`run` はそれが自分の引数と次の回に合うかを確かめ、合わなければ止まる。実装の検証にも同じ穴があったので、両方の段に効かせる（実装の検証の要件の「写しの中だけで動く」を強める方向で、振る舞いを狭めるだけ）。

## Risks / Trade-offs

- [Codex が `over-scope` を出しすぎる・出さなすぎる] → 指摘ごとに Why の引用を必須にし、判断は人。最初の試しで偏りを見る。
- [read-only サンドボックスと権限プロファイルの併用が動かない] → codex 0.175.0 で動くことを確かめた（4.1）。将来の版で動かなくなったら、`workspace-write` に戻さず、Codex の失敗として止まる（読み取り専用でない仕様の検証はしない）。
- [仕様の検証の指摘に応じて計画を直すと、手戻りがかえって増える] → 上限 1 回、任意、範囲の判断は人。
- [写しに repo 全体を渡すので、送る量は実装の検証と同じ] → 許可リストと読み取り禁止は同じものを使う。

## Migration Plan

追加だけで、既存の呼び方（`--phase` を付けない `prepare` / `run`）は今までどおり実装の検証として動く。プラグインの version を 0.2.0 に上げる。戻すときはプラグインを前の version に戻すだけ。
