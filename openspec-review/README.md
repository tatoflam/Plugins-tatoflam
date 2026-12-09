# openspec-review

OpenSpec の変更を、実装した Claude とは別のモデル（OpenAI の Codex）に**敵対的に**検証させるプラグインです。

- propose・apply は Claude、review・validate は Codex が担当します
- Codex は成果物をジュニアのエンジニアのものとみなして疑い、使い捨ての git worktree の中で実際に動かして反証を探します
- Codex の答えは JSON Schema で縛ります（重大度・分類・場所・主張・根拠・再現手順・確度）
- Claude は Codex の指摘を 1 件ずつ再現してから、直すか、理由を付けて退けます。そのあと再検証させます（最大 2 回）
- 経過は `openspec/changes/<change>/codex-review.md` と `codex-review/round-<n>.json` に残ります。archive すると変更と一緒に移ります

## 3 つの検証の分担

| 段 | 誰が | 何を見るか |
|---|---|---|
| `openspec validate --strict` | CLI | 成果物の構造。これが通らなければ Codex を呼びません |
| `openspec-verify-change`（OpenSpec の custom プロファイル、任意） | Claude | タスクの完了状況、要件と実装の対応（助言） |
| **`openspec-codex-review`**（このプラグイン） | Codex | 仕様との食い違い、抜けたテスト、境界条件、セキュリティ、黙って失敗する箇所を、動かして反証する |

## 使い方

apply が終わったら、次を呼びます:

```
/openspec-review:openspec-codex-review <change>
```

または「Codex で検証して」と頼みます。この段は任意で、archive の動きは変わりません。対象の repo の `.claude/` も書き換えません。

## 準備（初回だけ）

0. プラグインを入れる: `/plugin install openspec-review --marketplace tatoflam/Plugins-tatoflam`
1. Codex CLI を入れます。公式の手順は `curl -fsSL https://chatgpt.com/codex/install.sh | sh` です（npm / Homebrew もあります）
2. Codex にログインします（初回の起動で「Sign in with ChatGPT」を選びます。`codex login` というコマンドもあるはずですが、`codex --help` で確かめてください）。ChatGPT のプランの枠で動くので、API の従量課金はかかりません
3. `codex exec --help` で、次の節のフラグが今の版にあるか確かめます

## Codex の呼び方

worktree の中で次を実行し、プロンプトは stdin から渡します:

```
codex exec --sandbox workspace-write --ephemeral --output-schema schemas/findings.schema.json -o <tmp>/last-message.json -
```

- 公式文書（非対話モードのページ）で読んだもの: `exec`、stdin のプロンプト（`-`）、`--sandbox workspace-write`、`--ephemeral`、`--output-schema`、`-o`。ただしページの後半は要約でしか読めていないので、インストール後に `codex exec --help` と突き合わせます
- **まだ確かめていないこと**:
  - workspace-write のサンドボックスが worktree の外を読めるか（読めるなら、元の repo の `.env` も Codex から見えうる）
  - workspace-write でネットワークが既定で使えるか
  - モデルと reasoning effort の指定方法
  - 既定のモデル

  `codex exec --help` で確かめるまでは既定に入れません。必要なら `--codex-arg` で足します。

## 送信先の許可リスト

Codex に見せると、その repo のコードと成果物が OpenAI に送られます。そのため、`origin` の URL が許可リストに当たる repo だけを扱います。

- 既定（設定ファイルが無いとき）: GitHub / GitLab の `tatoflam/` の repo だけ
- 変えるには `~/.config/openspec-review/allowed-remotes.txt` に 1 行 1 つの正規表現を書きます（`#` で始まる行は注釈）。ファイルを作ると、既定は使われなくなります

```
# tatoflam 個人
^(git@|https://|ssh://git@)(github\.com|gitlab\.com)[:/]tatoflam/
# 会社の repo は、送ってよいと決めたものだけを個別に足す
```

`.gitignore` で無視されたファイル（`.env` など）は worktree に**写しません**。ただし、サンドボックスが worktree の外を読めるかどうかは未確認です（上の「まだ確かめていないこと」）。プロンプトでは worktree の外を読むことを禁じています。

## 費用

- ChatGPT のプラン（Plus / Pro など）でログインしていれば、プランの枠を使います。枠には 5 時間ごとと週ごとの上限があります
- 1 回の上限は 15 分（`--timeout`）です。1 つの変更につき最大 2 回までです（`--max-rounds`）。失敗した実行も数え、同じ回の失敗が 2 回になったら止まります
- API キーでログインすると、API の従量課金になります

## 中身

| パス | 役割 |
|---|---|
| `skills/openspec-codex-review/SKILL.md` | 流れ（選ぶ → prepare → 依存 → run → 再現と処置 → 記録 → 再検証 → cleanup） |
| `scripts/codex_review.py` | 機械的な手順（`prepare` / `run` / `cleanup`）。標準ライブラリだけで動きます |
| `schemas/findings.schema.json` | Codex の答えの形 |
| `prompts/adversarial-review.md` | Codex へのプロンプト |
| `tests/test_codex_review.py` | 偽の `codex` / `openspec` を使ったテスト（`python3 -m unittest discover -s openspec-review/tests`） |
