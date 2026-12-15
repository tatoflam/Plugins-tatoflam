---
name: openspec-codex-spec-review
description: Review the plan of an OpenSpec change (proposal / specs / design / tasks) by OpenAI Codex before apply — Codex reads the plan read-only and reports both what is missing (uncovered scenarios, ambiguity, contradictions, untestable requirements) and what is over-scoped (requirements no sentence of the proposal's Why supports), each with a quote and its Why link; Claude checks each finding against the artifacts and sorts it into accept / reject / human decides, sending every scope decision to the human. One round by default. Use after /opsx:propose and before apply, or when the user says "仕様を Codex で検証", "spec review", "作りすぎを見て", "openspec codex spec review".
---

# OpenSpec の変更の計画を Codex に検証させる（apply の前）

propose が済んだ計画を、実装の前に Codex に読ませる。見るのは 2 方向:

- **足りない**（missing）: 漏れているシナリオ、曖昧な言葉、矛盾、テストできない要件
- **作りすぎ**（over-scope）: proposal の Why に結びつかない要件、範囲の広げすぎ

Codex は材料を出す役で、**範囲を決めるのは人**。Claude は指摘を確かめて仕分けるだけで、人が決めるまで計画を書き換えない。任意の段で、apply・実装の検証・archive の動きは変えない。

機械的な部分は `${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py` の `--phase spec` が受け持つ（以下 `CR`）。出力は 1 行の JSON。終了コード 2 は前提で止まった（Codex には何も送っていない）、3 は Codex の実行の失敗。

## 1. 変更を選ぶ

- 名前が与えられればそれを使う。無ければ `openspec list --json` から、計画（tasks まで）がそろい、apply を始めていない変更を選ぶ。複数なら tato に聞く
- 「Using change: <name>」と告げる

## 2. 準備（prepare）

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" prepare "$(git rev-parse --show-toplevel)" <change> --phase spec
```

止まる条件は実装の検証と同じ（codex が無い・`openspec validate --strict` が通らない・`origin` が許可リストに無い）。加えて、仕様の検証は**変更ごとに 1 回まで**（`spec-round-1.json` があれば止まる）。止まったら `message` をそのまま tato に伝えて終わる。上限は tato が言ったときだけ `--max-rounds` で上げる。上げるときは prepare と run の**両方**に同じ `--max-rounds` を付ける（run も回の上限を確かめるため）。

写しには commit 前の計画も入る。依存は入れなくてよい（Codex は動かさない）。

**費用**: 実行の前に、tato の ChatGPT のプランの枠を使うこと、1 回の上限が 10 分であることを一言伝える。

## 3. 実行（run）

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" run "$(git rev-parse --show-toplevel)" <change> \
  --worktree <worktree> --phase spec
```

- Codex は読み取り専用のサンドボックスで動く。`--base` は要らない
- prepare で `--max-rounds` を付けたときは、run にも同じ値を付ける
- `run_in_background` で走らせ、終わりの通知を待つ
- 成功すると `codex-review/spec-round-<n>.json` に保存され、`verdict`（ready / revise）、重大度ごとの件数、方向ごとの件数（`directions`）が返る
- 終了コード 3 なら `log` を読んで原因を tato に伝える。失敗は `codex-review/spec-failures.jsonl` に数えられる（実装の検証とは別）

### herder の中で動いているとき（`hc` があり、`HC_TERMINAL_ID` が設定されている）

`run` を herder の子の端末で起こし、`hc ls` で誰が何をしているか見えるようにする。上のコマンドの代わりに:

```bash
SPACE="$(hc get "$HC_TERMINAL_ID" --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["labels"].get("herdr.space",""))')"
HERDR=(); [ -n "$SPACE" ] && HERDR=(--label herdr.space="$SPACE" --label herdr.tab=cx-s<n>)  # zsh でも bash でも語に分かれる
hc run --bg --no-notify --name <名前> --cwd "$(git rev-parse --show-toplevel)" \
  --label role=codex-review --label phase=spec --label change=<change> --label round=<n> \
  "${HERDR[@]}" \
  -- env PATH="$PATH" TMPDIR="$TMPDIR" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" run \
  "$(git rev-parse --show-toplevel)" <change> --worktree <worktree> --phase spec
```

- `<名前>` は `cx-s<n>-<change>` を 32 文字で切ったもの（`a-z 0-9 - _` 以外は `-` に）。`<n>` は prepare が返した `round`
- `herdr.space` は親（この Claude の端末）と同じにし、`herdr.tab` を `cx-s<n>` にする。herdr のアプリのウィンドウに出て、tato が横から見られるようにするため（親に `herdr.space` が無ければ付けない）
- `PATH` と `TMPDIR` を渡すのは、端末の環境が違っても `codex` が見つかり、写しの置き場が prepare と同じになるようにするため
- 終わりは Bash の `run_in_background` で `hc wait <名前> --timeout 660` を走らせて待つ。`reason: timeout` や `reason: message`（誰かからの連絡）で戻ったら、`result.json` がまだ無いことを確かめて待ち直す
- 結果は画面ではなく `<worktree の親>/result.json`（標準出力と同じ 1 行の JSON）から読む。読んだら `hc rm <名前>` で端末を消す
- tato は `hc read <名前>` / `hc attach <名前>` で Codex の進み具合を見られる
- `hc run` が名前の重なりで失敗したら、名前を変えずに tato に伝えて止まる
- herder が無いときは上のコマンドを `run_in_background` で走らせる（Codex の出力は標準エラーとログに出る。結果は標準出力の最後の 1 行か `result.json`）

## 4. 指摘を確かめて仕分ける

各指摘について、まず `quote` が `location` の成果物に本当にあるか、`why_link` が null でなければその文が proposal の Why にあるかを確かめる（null は「結びつく Why が無い」という主張なので、それだけで退けない）。合わないものは、方向にかかわらず（`over-scope` でも）「退ける」にする。確かめに残った指摘を次のように分ける:

| 仕分け | どんなとき |
|---|---|
| **人が決める** | `over-scope` の指摘すべて。要件・シナリオ・タスクを**足す** `missing` の指摘。Why の読み方が分かれるもの |
| **反映する案** | 範囲を変えない直し（曖昧な言葉の定義、成果物どうしの食い違いの解消、確かめ方の無いタスクに確かめ方を足す） |
| **退ける** | 引用や Why が成果物と合わない、既に書いてある、指摘が誤り。根拠の箇所を書く |

「反映する案」も、tato が**指摘ごとに**決めるまでは成果物を書き換えない。案を示しただけでは決まったことにならない。決まらなかった指摘の箇所は直さない。

## 5. 記録して人に示す

`openspec/changes/<change>/codex-review.md` に `## Spec review` の節を足す（ファイルが無ければ作る。実装の検証の節と並べる）:

```markdown
## Spec review <n>（<YYYY-MM-DD>、verdict <ready|revise>）

Codex の要約: <summary を 1〜2 行>

| ID | 方向 | 重大度 | 分類 | 場所 | 指摘 | Why との対応 | 仕分け | 理由 |
|---|---|---|---|---|---|---|---|---|
| S1 | missing | major | missing-scenario | specs/x/spec.md / Requirement: A | … | 「…」 | 人が決める | 要件が増える |
| S2 | over-scope | minor | unjustified | design.md / D3 | … | なし | 人が決める | 消すかは範囲の判断 |
| S3 | missing | major | ambiguity | proposal.md / What Changes | … | 「…」 | 反映する案 | 「秘密」の定義を足すだけで範囲は変わらない |

人が決めること: <件数>（下に一覧）
```

そのあと tato に、「人が決める」を 1 件ずつ短く示し（何を足す・消すか、Why との対応、Claude の推奨）、決めてもらう。「反映する案」も 1 件ずつ（どこをどう直すか）示して可否をもらう。「反映する案」だけの検証でも、この段は飛ばさない。決まったら `openspec-update-change` の流れで計画を直し、`openspec validate --strict` を通し、記録の「仕分け」の横に決定を書き足す。

## 6. 片付け（必ず）

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" cleanup --worktree <worktree>
```

herder で起こした端末が残っていれば `hc rm <名前>` で消す（`result.json` は写しと一緒に消える）。

## やらないこと

- Codex に計画を書き換えさせない。Claude も、人が決めるまで書き換えない
- 範囲の判断（足す・消す）を Claude や Codex が決めない
- `verdict` は Codex の答えではなく、ヘルパーが指摘から計算し直した値を使う（`codex_verdict` があれば Codex の判定と食い違っている）
- 許可リストを自分で広げない。`--sandbox danger-full-access` を使わない
- 対象の repo の `.claude/` や、OpenSpec が生成した `openspec-*` スキルを書き換えない
- 2 回目以降を tato の指示なしに回さない
