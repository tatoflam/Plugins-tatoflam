# Design

## Context

- OpenSpec 2.2.0 の `core` プロファイルは propose / explore / apply / update / sync / archive です。生成されたスキル（`.claude/skills/openspec-*`）を書き換えると、`openspec update` で上書きされます
- Codex CLI について公式文書で確かめたこと:
  - `codex exec` で対話なしに実行できます。プロンプトは stdin（`-`）から渡せます
  - 既定のサンドボックスは read-only で、`--sandbox workspace-write` を付けるとファイルを書けます
  - `--output-schema <file>` で最後の答えを JSON Schema に沿わせ、`-o <file>` で最後のメッセージをファイルに書き出せます
  - `--ephemeral` を付けるとセッションの記録を残しません
  - 認証は保存済みのログイン（ChatGPT のプラン）を使います
- まだ確かめていないこと（インストール後に `codex exec --help` で確かめます）: workspace-write でネットワークが既定で使えるか、`-C`・`-m`、reasoning effort の指定方法、既定のモデル

## Goals / Non-Goals

**Goals:**
- Codex を呼ぶ前後の機械的な手順（前提の確認・送信先の確認・worktree の作成と削除・codex の実行・答えの検査と保存・回数の管理）をスクリプトに閉じ込め、テストできるようにする
- 判断を伴う手順（指摘の再現・修正か却下か・記録・tato への相談）はスキル（Claude）が担う

**Non-Goals:**
- archive の前の必須の関門にすること（まず任意で試す）
- 他の repo へ `sync-repo.sh` で配ること（試しの後に決める）
- Codex のインストール・ログイン・課金の設定（手順を示すだけ）
- OpenAI 以外のレビュアーへの切り替え

## Decisions

### D1. 新しいプラグイン `openspec-review` として置く
- dev-standards は「1 回の編集ごとに機械で検査する」もので、外部の課金とモデルを使うものを混ぜない
- プラグインに置けば、OpenSpec が生成したファイルも、対象の repo の `.claude/` も変えずに `/openspec-review:openspec-codex-review <change>` で呼べる
- 別案: 対象の repo に `.claude/skills/` として写す → 試しの段では外向きの変更になるので採らない

### D2. 機械的な手順は `scripts/codex_review.py` に、サブコマンドで分ける
- `prepare <repo> <change>`: codex の有無 → `openspec validate --strict` → 許可リスト → 回数の上限 → worktree の作成。JSON で `worktree`・`round`・`base` を返す
- `run <repo> <change> --worktree <wt>`: プロンプトを組み立て、worktree の中で `codex exec` を走らせ、答えを検査して `openspec/changes/<change>/codex-review/round-<n>.json` に保存する
- `cleanup --worktree <wt>`: スナップショットのフォルダを消す（引数名は worktree のまま）
- 分ける理由: `prepare` と `run` の間で、Claude が worktree の中に依存パッケージを入れる（`uv sync`・`npm ci` など）。repo ごとに違うので、スクリプトでは決め打ちしない
- Python の標準ライブラリだけを使う。bash より `subprocess` の timeout と JSON の扱いが確か
- 別案: 1 本の bash スクリプト → macOS には `timeout` が無く、JSON の検査も弱いので採らない

### D3. スナップショットの作り方
- `git clone --no-hardlinks --no-checkout <repo>` の後に HEAD を detached で checkout し、`origin` を外す。git worktree にしないのは、worktree は元の repo の `.git` を読む必要があり、元の repo をサンドボックスから読めなくできないため（D9）
- 元の作業ツリーの `git diff HEAD --binary` を worktree に `git apply` する
- `git ls-files --others --exclude-standard` の未追跡ファイルを写す（無視されたファイルは写らない）
- worktree の中で一時のコミットを作る（`--no-verify`、名前は `openspec-review`）。これで Codex は `git diff <base>..HEAD` だけで変更の全体を見られる。detached なのでブランチは増えない
- `base` の既定は「変更のフォルダ `openspec/changes/<change>/` を最初に足した commit の親」（root の commit なら空の木）。変更のフォルダがまだ commit されていなければ、`origin/HEAD`（無ければ `main` / `master`）と HEAD の merge-base。`--base` で変えられる。merge-base だけにすると、main に commit・push した後は base = HEAD になり差分が空になるため
- 差分が空なら prepare で止める（Codex に空の変更を見せて pass させない）
- worktree の親フォルダ `$TMPDIR/openspec-review` は 0700 で作り、シンボリックリンクでないこと・自分の持ち物であることを確かめる（共有の `/tmp` での競合を防ぐ）
- スナップショットは `$TMPDIR/openspec-review/<repo>-<change>-r<n>-*/wt` に置く。repo の外に置くので、元の repo の `git status` に出ない

### D4. 許可リスト
- 設定ファイル `~/.config/openspec-review/allowed-remotes.txt` に、1 行 1 つの正規表現を書く（`#` の行は注釈）
- ファイルが無いときの既定は `^(git@|https://|ssh://git@)(github\.com|gitlab\.com)[:/]tatoflam/`
- `origin` の URL と照らす。`origin` が無ければ拒む

### D5. Codex の呼び方
- 呼び方: `codex exec --sandbox workspace-write --ephemeral --output-schema <schema> -o <tmp>/last.json -`（cwd は worktree、プロンプトは stdin）
- `--codex-arg` を繰り返して追加の引数を渡せる（モデルや reasoning effort の指定は、インストール後に確かめてから既定にする）
- timeout は既定 900 秒（`--timeout`）。超えたらプロセスグループごと止める
- 答えの検査: JSON として読み、スキーマの必須の項目と列挙の値を標準ライブラリで確かめる（jsonschema には頼らない）

### D6. 答えの形（`schemas/findings.schema.json`）
- 全体: `verdict`（pass / fail）、`summary`、`findings[]`、`commands_run[]`
- 各指摘: `id`、`severity`（critical / major / minor）、`category`、`file`、`line`（整数か null）、`claim`、`evidence`、`repro`、`confidence`（high / medium / low）
- OpenAI の structured output の制約に合わせ、すべてのオブジェクトに `additionalProperties: false` を付け、すべてのプロパティを `required` にする

### D7. プロンプト（`prompts/adversarial-review.md`）
- 立場: 「これはジュニアのエンジニアの成果物で、誤っている前提で反証を探せ」
- 見る観点: 仕様との食い違い、抜けたテスト、境界条件、セキュリティ、黙って失敗する箇所
- 縛り:
  - 主張には実際に走らせたコマンドと出力を添える。走らせていない主張の confidence は low にする
  - スタイルの好みは指摘しない
  - 元の repo の外や、ネットワークの先に書き込まない
  - 直さない（指摘だけ）
- 2 回目は、1 回目の指摘と Claude の処置（`codex-review.md`）を渡す。「直した」は本当に直ったかを、「退けた」は理由が正しいかを確かめさせる

### D9. サンドボックスからの読み取りを絞る
- 0.175.0 で試した結果（`codex sandbox`）: `:workspace`（workspace-write）でも `:read-only` でも、**読み取りはディスク全体に開いている**（`~/.ssh` も読める）。書き込みは作業フォルダと一時フォルダに限られ、ネットワークは既定で切れている
- `-c` で一時の permission profile を作れば読み取りを禁じられる。`default_permissions="openspec_review"`、`permissions.openspec_review.extends=":workspace"`、`permissions.openspec_review.filesystem={"<path>"="deny", ...}` の形。`~/.codex/config.toml` は書き換えない
- 禁じる既定（あるものだけ）: 元の repo、`~/repo`、認証情報（`~/.ssh`・`~/.aws`・`~/.gnupg`・`~/.config`・`~/.netrc`・`~/.git-credentials`・`~/.npmrc`・`~/.pypirc`・`~/.codex`・`~/.claude`・`~/.docker`・`~/.kube`）、`~/Library`、シェルの履歴、一時フォルダに残るほかのスナップショット。`~/.gitconfig` は git が読めないと止まるので外す。禁止の一覧方式なので、一覧に無い場所は読める（許可の一覧方式は、テストに要るツールの置き場所が repo ごとに違うので採らない）。`~/.config/openspec-review/deny-read.txt` で足せる
- 本物の `codex sandbox` で、元の repo が読めず、スナップショットの中では `git diff` と書き込みができることをテストで確かめる（codex がある環境だけ）
- `codex exec` の中で、`--sandbox workspace-write` とこのプロファイルを一緒に指定してよいかは、ログイン後の初回の実行で確かめる

### D8. 記録と回数
- 機械の記録: `openspec/changes/<change>/codex-review/round-<n>.json`
- 人の記録: `openspec/changes/<change>/codex-review.md`（Claude が書く。回ごとに指摘の一覧と処置）
- 回数は既存の `round-*.json` の数で数える。上限は既定 2（`--max-rounds`）
- 失敗した実行は `codex-review/failures.jsonl` に残し、同じ回の失敗が 2 回になったら止める（15 分の実行を際限なくやり直さない）
- archive するとフォルダごと `changes/archive/` に移るので、記録も一緒に残る

## Risks / Trade-offs

- [workspace-write でネットワークが使えないと、依存パッケージを取れずテストが走らない] → `prepare` の後に Claude が worktree の中で依存を入れてから `run` する
- [Codex がもっともらしい誤った指摘を出す] → 根拠のコマンドと出力を必須にし、Claude が再現できたものだけを直す
- [ChatGPT のプランの利用枠を使い切る] → 1 回 15 分の timeout と、回数の上限 2 で縛る
- [`codex exec` のフラグが版によって変わる] → 使うフラグは公式文書で確かめたものに絞る。インストール後に `--help` で確かめ、違えばスクリプトを直す
- [スナップショットが残る（Claude が途中で止まった場合）] → 元の repo には登録されないので害は小さい。`cleanup` を SKILL.md の必須の手順にする
- [許可リストの判定が URL の書き方の違いで漏れる] → テストで ssh / https の両方を確かめる
- [サンドボックスの読み取りは既定でディスク全体] → D9 の permission profile で、元の repo・他の repo・認証情報を読めなくする。禁止の一覧に無い場所は読めるので、プロンプトでもスナップショットの外を読むことを禁じる
