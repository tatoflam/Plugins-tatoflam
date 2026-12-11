## 1. 答えの形とプロンプト

- [x] 1.1 `openspec-review/schemas/spec-findings.schema.json` を足す（D4。`quote` は空でない文字列、すべての object で追加の項目を許さない。Codex の structured output が受け付ける範囲に留めるため、空でないことは形ではなくヘルパーで確かめる）。確かめ方: 形の検査のテストで、引用の無い指摘・未知の方向が弾かれる
- [x] 1.2 `openspec-review/prompts/spec-review.md` を足す（D6。2 方向・Why との対応・動かさない・書き換えない・答えは JSON だけ）。確かめ方: プレースホルダがすべて埋まることをテストする

## 2. ヘルパー `scripts/codex_review.py`

- [x] 2.1 `prepare` / `run` に `--phase spec|code`（既定 code）を足す。spec では差分が空でも止めず、回数を `spec-round-*.json`・失敗を `spec-failures.jsonl` で数え、既定の上限を 1 にする（D1・D2・D5）。確かめ方: 偽の codex で、spec の 2 回目が既定で断られ、その後の実装の検証が round 1 から始まるテスト
- [x] 2.2 spec では `--sandbox read-only` と `extends = ":read-only"` のプロファイルで呼び、時間の上限の既定を 600 秒にする（D3・D9）。確かめ方: 偽の codex に渡った引数をテストで確かめる。写しのファイルが検証の前後で変わらないこと（偽の codex では確かめられないので、本物では 4.1 で確かめる）
- [x] 2.3 spec の答えを `spec-findings.schema.json` で検査し、方向ごとの件数を返す。確かめ方: 正しい答えが保存され、形に合わない答えは保存されないテスト
- [x] 2.4 既存のテストがすべて通り、`ruff check --config dev-standards/scripts/ruff.toml openspec-review` がきれいなことを確かめる

## 3. スキルと文書

- [x] 3.1 `openspec-review/skills/openspec-codex-spec-review/SKILL.md` を足す（D7・D8: 変更を選ぶ → prepare → run → 指摘を確かめて 3 つに分ける → `codex-review.md` の `## Spec review` 節に記録 → 人に「人が決める」を示す → cleanup）。確かめ方: `claude -p --plugin-dir openspec-review` でスキルが見え、`${CLAUDE_PLUGIN_ROOT}` が解決される
- [x] 3.2 README に仕様の検証の使い方・費用・2 つの検証の違いを足し、`plugin.json` と `marketplace.json` の version を 0.2.0 にする。確かめ方: `python3 -m json.tool` で両方が読める

## 4. 通しの確認

- [ ] 4.1 この変更自身（add-codex-spec-review）に仕様の検証を 1 回かけ、read-only サンドボックスとプロファイルの併用が動くこと、記録が残ることを確かめる（実行前に費用の見込みを tato に示して OK を取る）

## Workflow follow-up

- commit・push（main に直接）
- 試しの結果を見て、notify-cli など次の変更でも使うかを tato と決める
- archive
