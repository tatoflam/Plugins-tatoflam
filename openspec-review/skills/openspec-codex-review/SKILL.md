---
name: openspec-codex-review
description: Adversarial review of an applied OpenSpec change by OpenAI Codex — a second model treats the change as a junior engineer's work, runs things in a disposable git worktree to find counter-evidence, and returns schema-bound findings; Claude then reproduces each finding before fixing or rejecting it, records the outcome, and re-reviews (max 2 rounds). Use after /opsx:apply finishes and before archive, or when the user says "Codex で検証", "codex review", "敵対的レビュー", "openspec codex review".
---

# OpenSpec の変更を Codex に敵対的に検証させる

propose・apply は Claude、review・validate は Codex。Codex には成果物を**ジュニアのエンジニアのもの**とみなして疑わせ、
Claude は Codex の指摘も**鵜呑みにせず**、再現してから直す。任意の段で、archive の動きは変えない。

手順は `${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py` が機械的な部分を受け持つ（以下 `CR`）。
出力は 1 行の JSON。終了コード 2 は前提で止まった（Codex には何も送っていない）、3 は Codex の実行の失敗。

## 1. 変更を選ぶ

- 名前が与えられればそれを使う。無ければ `openspec list --json` から、タスクが全部済んだ変更を選ぶ。複数なら tato に聞く
- 「Using change: <name>」と告げる

## 2. 準備（prepare）

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" prepare "$(git rev-parse --show-toplevel)" <change>
```

順に確かめ、どれかで止まったら `message` をそのまま tato に伝えて終わる（自分で回り道しない）:
1. `codex` が PATH にあるか（無ければ入れ方を示して止まる。他のモデルで代わりにしない）
2. `openspec validate <change> --strict` が通るか（通らなければ validate の指摘を直すのが先）
3. `origin` が送信先の許可リストにあるか（既定は tatoflam の repo だけ。会社の repo は tato の OK を取ってから `~/.config/openspec-review/allowed-remotes.txt` に足す。**自分で足さない**）
4. 回数の上限（2 回）を超えていないか

成功すると `{"worktree", "round", "base", "change_dir"}` が返る。
`worktree` は作業ツリーのいまの写し（独立した clone）です。未コミット・未追跡のファイルを含み、`.env` など無視されたファイルは含みません。元の作業ツリーは変わりません。Codex のサンドボックスからは、元の repo・`~/repo`・認証情報のフォルダを読めなくします。

**費用**: 初回の実行の前に、tato の ChatGPT のプランの枠を使うこと、1 回の上限が 15 分であることを一言伝える。

## 3. スナップショットの中で依存を入れる

Codex にテストを走らせるため、repo の流儀で依存を入れる（例: `uv sync` / `pip install -e .[dev]` / `npm ci`）。**スナップショット（`worktree`）の中で**走らせます。Codex のサンドボックスはネットワークが切れているので、依存は Codex に入れさせず、ここで入れます。
元の repo の `.venv` や `node_modules` を写したり、リンクしたりしない。秘密が要るテストは走らせない（Codex に秘密を渡さない）。

## 4. 実行（run）

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" run "$(git rev-parse --show-toplevel)" <change> \
  --worktree <worktree> --base <base>
```

- `--timeout`（既定 900 秒）、`--codex-arg`（`codex exec` に足す引数。繰り返し可）で調整できる
- Bash の timeout は 15 分を超えるので `run_in_background` で走らせ、終わりの通知を待つ
- 成功すると `openspec/changes/<change>/codex-review/round-<n>.json` に答えが保存され、`verdict` と重大度ごとの件数が返る
- 終了コード 3 なら `log` を読み、原因（ログイン切れ・上限・答えの形の崩れ）を tato に伝える。失敗は `codex-review/failures.jsonl` に数えられ、同じ回の失敗が 2 回になると prepare が止まる。やり直すのは原因に手を打てたときだけ

## 5. 指摘を 1 件ずつ処置する

`round-<n>.json` の各指摘について:

1. **再現する**: `repro` を**元の作業ツリーで**走らせる（または `evidence` の主張を自分で確かめる）
2. 処置を決める:
   - 再現できた → 直す。直したら同じ再現手順で直ったことを確かめる。必要ならテストも足す
   - 再現できない → 直さない。試したことを書く
   - 仕様の範囲外、または指摘が誤り → 退ける。根拠（仕様の文・コード・実行結果）を書く
   - 直すには仕様を変える必要がある → 直さず tato に相談する（`proposal` / `specs` を黙って変えない）
3. `openspec/changes/<change>/codex-review.md` に記録する（下の雛形）

confidence が low の指摘も、まず再現を試す。再現できなければ退けてよい。

## 6. 再検証と上限

- 直した指摘が 1 件でもあれば、`cleanup` してから 2 に戻る（2 回目は、Codex が前回の処置を確かめる）
- 2 回目の後にまだ critical / major が「直した」以外で残るなら、それ以上回さず、残りを tato に示して判断を仰ぐ
- critical / major がすべて「直した」か、正当に退けたものだけなら完了。archive は tato の指示で別にする

## 7. 片付け（必ず）

成功・失敗にかかわらず、prepare で作った worktree を消す:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" cleanup --worktree <worktree>
```

## codex-review.md の雛形

```markdown
# Codex review: <change>

## Round <n>（<YYYY-MM-DD>、base <short-sha>、verdict <pass|fail>）

Codex の要約: <summary を 1〜2 行>

| ID | 重大度 | 分類 | 場所 | 指摘 | 処置 | 根拠 |
|---|---|---|---|---|---|---|
| F1 | critical | spec-mismatch | app.py:3 | … | 直した | `pytest -k x` が通るようになった（commit abc1234） |
| F2 | major | missing-test | — | … | 退けた | 仕様の「…」で範囲外としている |
| F3 | minor | edge-case | cli.py:40 | … | 再現できなかった | `…` を走らせたが主張どおりにならない |

残り: critical 0 / major 0（tato に相談するもの: なし）
```

## やらないこと

- Codex に直させない（Codex は指摘だけ。直すのは Claude）
- 許可リストを自分で広げない。`--sandbox danger-full-access` を使わない
- OpenSpec が生成した `.claude/skills/openspec-*` や、対象の repo の `.claude/` を書き換えない
- `openspec archive` をこのスキルの中でしない
