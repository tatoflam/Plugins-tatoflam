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
- prepare で `--max-rounds` を付けたときは、run にも同じ値を付ける（run も回の上限を確かめるため）
- Bash の timeout は 15 分を超えるので `run_in_background` で走らせ、終わりの通知を待つ
- 成功すると `openspec/changes/<change>/codex-review/round-<n>.json` に答えが保存され、`verdict` と重大度ごとの件数が返る
- 終了コード 3 なら `log` を読み、原因（ログイン切れ・上限・答えの形の崩れ・外から止められた）を tato に伝える。失敗は `codex-review/failures.jsonl` に数えられ、同じ回の失敗が 2 回になると prepare が止まる。やり直すのは原因に手を打てたときだけ

### herder の中で動いているとき（`hc` があり、`HC_TERMINAL_ID` が設定されている）

`run` を herder の子の端末で起こし、`hc ls` で誰が何をしているか見えるようにする。上のコマンドの代わりに:

```bash
SPACE="$(hc get "$HC_TERMINAL_ID" --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["labels"].get("herdr.space",""))')"
HERDR=(); [ -n "$SPACE" ] && HERDR=(--label herdr.space="$SPACE" --label herdr.tab=cx-c<n>)  # zsh でも bash でも語に分かれる
hc run --bg --no-notify --name <名前> --cwd "$(git rev-parse --show-toplevel)" \
  --label role=codex-review --label phase=code --label change=<change> --label round=<n> \
  "${HERDR[@]}" \
  -- env PATH="$PATH" TMPDIR="$TMPDIR" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" run \
  "$(git rev-parse --show-toplevel)" <change> --worktree <worktree> --base <base>
```

- `<名前>` は `cx-c<n>-<change>` を 32 文字で切ったもの（`a-z 0-9 - _` 以外は `-` に）。`<n>` は prepare が返した `round`
- `herdr.space` は親（この Claude の端末）と同じにし、`herdr.tab` を `cx-c<n>` にする。herdr のアプリのウィンドウに出て、tato が横から見られるようにするため（親に `herdr.space` が無ければ付けない）
- `PATH` と `TMPDIR` を渡すのは、端末の環境が違っても `codex` が見つかり、写しの置き場が prepare と同じになるようにするため
- 終わりは Bash の `run_in_background` で `hc wait <名前> --timeout 960` を走らせて待つ。`reason: timeout` や `reason: message`（誰かからの連絡）で戻ったら、`result.json` がまだ無いことを確かめて待ち直す
- 結果は画面ではなく `<worktree の親>/result.json`（標準出力と同じ 1 行の JSON）から読む。読んだら `hc rm <名前>` で端末を消す
- tato は `hc read <名前>` / `hc attach <名前>` で Codex の進み具合を見られる
- `hc run` が名前の重なりで失敗したら、名前を変えずに tato に伝えて止まる
- herder が無いときは上のコマンドを `run_in_background` で走らせる（Codex の出力は標準エラーとログに出る。結果は標準出力の最後の 1 行か `result.json`）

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

herder で起こした端末が残っていれば `hc rm <名前>` で消す（`result.json` は写しと一緒に消える）。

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
