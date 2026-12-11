# Proposal

## Why

OpenSpec の開発で、propose・apply をした Claude が自分の成果物を自分で確かめても、同じ思い込みを見逃しやすい。既存の `openspec validate` は成果物の構造しか見ず、`openspec-verify-change` も Claude 自身が要件と実装を突き合わせる助言的なものにとどまる。別のモデル（OpenAI の Codex）に、成果物をジュニアのエンジニアのものとみなして疑わせ、実際に動かして反証を探させる段を、どの repo でも同じ形で使えるようにしたい。

## What Changes

- 新しいプラグイン `openspec-review` を足し、`.claude-plugin/marketplace.json` に登録する
- スキル `openspec-codex-review` を足す。apply の後・archive の前に、任意で呼ぶ（必須の関門にはしない）
  - 前提として `openspec validate <change> --strict` を通す。通らなければ Codex を呼ばない
  - 送ってよい repo の許可リストで確かめる（既定は tatoflam 個人の repo だけ）
  - 作業ツリーのいまの状態（未コミットと、無視されていない未追跡のファイルを含む）を使い捨ての独立した clone（スナップショット）に写し、その中で `codex exec` を workspace-write のサンドボックスで走らせる。サンドボックスからは、元の repo・他の repo・認証情報のフォルダを読めなくする
  - Codex の答えを JSON Schema で縛る（指摘ごとに重大度・分類・場所・主張・実行したコマンドと出力・再現手順・確度）
  - Claude は指摘を 1 件ずつ再現してから直すか、理由を付けて退ける。直したら再検証する。上限は 2 回
  - 経過と結果を変更のフォルダの `codex-review.md` に残す
- ヘルパー `scripts/codex_review.py`（標準ライブラリだけ）、答えの形 `schemas/findings.schema.json`、敵対的な検証のプロンプト `prompts/adversarial-review.md`、それらのテスト
- このリポジトリに OpenSpec を入れる（`openspec init` 済み）

## Capabilities

### New Capabilities

- `openspec-codex-review`: OpenSpec の変更を、実装した Claude とは別のモデル（Codex）が敵対的に検証し、その指摘を Claude が再現・反映するまでの振る舞い（前提条件、送信先の制限、隔離、出力の形、繰り返しの上限、記録）

### Modified Capabilities

（なし）

## Impact

- 追加: `openspec-review/`（plugin.json、skills、scripts、schemas、prompts、tests、README）、`.claude-plugin/marketplace.json` への登録、トップの README の一覧
- 依存: Codex CLI（tato がインストールし、ChatGPT のプランでログインする）、git、openspec CLI、Python 3.11+
- 外部送信: スキルを使った repo のコードと変更の成果物が OpenAI に送られる。許可リストにある repo に限る
- 他の repo の `.claude/` は変えない（プラグインとして呼ぶ）
