# Tasks

## 1. プラグインの骨組み

- [x] 1.1 `openspec-review/.claude-plugin/plugin.json` を作り、`.claude-plugin/marketplace.json` とトップの README に登録する（`python3 -m json.tool` で両方の JSON が読めることを確かめる）

## 2. 答えの形とプロンプト

- [x] 2.1 `openspec-review/schemas/findings.schema.json` を書く（すべてのオブジェクトが `additionalProperties: false` で、すべてのプロパティが `required` であることをテストで確かめる）
- [x] 2.2 `openspec-review/prompts/adversarial-review.md` を書く（変更名・変更のフォルダ・base・回数・前回の記録の差し込み口があることを、組み立てのテストで確かめる）

## 3. ヘルパー `scripts/codex_review.py`

- [x] 3.1 `prepare`: codex の有無、`openspec validate --strict`、許可リスト、回数の上限、worktree の作成（未コミットと未追跡を含み、無視されたファイルを含まない）を実装し、偽の `codex` と `openspec` を PATH に置いたテストで、各シナリオ（validate の失敗、会社の repo の拒否、origin 無し、3 回目の拒否、`.env` が写らない、元の作業ツリーが変わらない）を確かめる
- [x] 3.2 `run`: プロンプトの組み立て、`codex exec` の実行、timeout、答えの検査と `round-<n>.json` への保存を実装し、偽の `codex` で、正しい答え・壊れた答え・timeout の 3 通りをテストで確かめる
- [x] 3.3 `cleanup`: worktree を消し、`git worktree list` から消えることをテストで確かめる
- [x] 3.4 ruff（dev-standards の hook）で指摘が出ないことを確かめる

## 4. スキル

- [x] 4.1 `openspec-review/skills/openspec-codex-review/SKILL.md` を書く（流れ: 変更を選ぶ → prepare → 依存の準備 → run → 指摘ごとの再現と処置 → `codex-review.md` → 再検証 → cleanup → 上限で tato に相談）。`codex-review.md` の雛形を含める
- [x] 4.2 `openspec-review/README.md` に、Codex のインストールとログインの手順、許可リストの設定、費用の考え方、確かめていない Codex のフラグを書く

## 5. 通しの確認

- [x] 5.1 偽の `codex` を使い、このリポジトリの変更に対して prepare → run → cleanup を通す（`round-1.json` ができ、worktree が残らないこと）
- [x] 5.2 tato が Codex を入れた後、`codex exec --help` でフラグ（`--sandbox`・`--ephemeral`・`--output-schema`・`-o`・stdin の `-`・モデルと reasoning effort）と、workspace-write の読み取り範囲・ネットワークを確かめ、違いがあれば直す（0.175.0: フラグはすべてある。読み取りが全開だったので D9 の読み取り禁止を足した。`--sandbox` とプロファイルの併用は 5.3 の初回で確かめる）
- [x] 5.3 試しの repo（tatoflam/notify-cli）で、小さな変更を propose → apply → Codex の検証 → 指摘の反映まで通す（実行前に費用の見込みを示して tato の OK を取る）（`notify check`、tatoflam/notify-cli@b4a9b3c。2 回とも verdict fail・指摘 7 件ずつ、14 件すべて再現して直した。`--sandbox workspace-write` と読み取り禁止のプロファイルの併用は 0.175.0 で動いた。失敗した実行は 0 回。tato の指示で round 3 を 1 回追加し、指摘 6 件を直して tatoflam/notify-cli@dd48381、archive は @7322e40）

## Workflow follow-up

- commit・push（main に直接）
- 試しの後、必須の関門にするか・他の repo に配るかを tato と決める（2026-12-11: 任意のまま archive。配布は未定）
- archive（2026-12-11、tato の指示）
