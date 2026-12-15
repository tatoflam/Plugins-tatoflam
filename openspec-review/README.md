# openspec-review

OpenSpec の変更を、実装した Claude とは別のモデル（OpenAI の Codex）に**敵対的に**検証させるプラグインです。

- propose・apply は Claude、review・validate は Codex が担当します
- Codex は成果物をジュニアのエンジニアのものとみなして疑い、使い捨てのスナップショット（独立した clone）の中で実際に動かして反証を探します。サンドボックスからは元の repo や認証情報を読めなくします
- Codex の答えは JSON Schema で縛ります（重大度・分類・場所・主張・根拠・再現手順・確度）
- Claude は Codex の指摘を 1 件ずつ再現してから、直すか、理由を付けて退けます。そのあと再検証させます（最大 2 回）
- apply の前に、計画（proposal / specs / design / tasks）だけを Codex に読ませる**仕様の検証**もできます（任意、1 回）。「足りない」と「作りすぎ」の両方を、proposal の Why との対応つきで指摘させ、範囲の判断は人がします
- 経過は `openspec/changes/<change>/codex-review.md` と `codex-review/round-<n>.json`・`spec-round-<n>.json` に残ります。archive すると変更と一緒に移ります

## 3 つの検証の分担

| 段 | 誰が | 何を見るか |
|---|---|---|
| `openspec validate --strict` | CLI | 成果物の構造。これが通らなければ Codex を呼びません |
| `openspec-verify-change`（OpenSpec の custom プロファイル、任意） | Claude | タスクの完了状況、要件と実装の対応（助言） |
| **`openspec-codex-spec-review`**（このプラグイン、apply の前） | Codex | 計画の漏れ・曖昧さ・矛盾・テストできない要件と、Why に結びつかない要件（作りすぎ）を読んで指摘する。動かさない |
| **`openspec-codex-review`**（このプラグイン、apply の後） | Codex | 仕様との食い違い、抜けたテスト、境界条件、セキュリティ、黙って失敗する箇所を、動かして反証する |

## 使い方

propose が終わったら（apply の前）、計画を検証させられます:

```
/openspec-review:openspec-codex-spec-review <change>
```

または「仕様を Codex で検証して」と頼みます。Codex は読み取り専用のサンドボックスで計画と既存の spec・コードを読むだけです。Claude は指摘を「反映する案」「退ける」「人が決める」に分け、作りすぎの指摘と要件を足す指摘は必ず人に上げます。人が決めるまで計画は書き換えません。

apply が終わったら、次を呼びます:

```
/openspec-review:openspec-codex-review <change>
```

または「Codex で検証して」と頼みます。この段は任意で、archive の動きは変わりません。対象の repo の `.claude/` も書き換えません。

## herder で見る

Claude が herder（`hc`）の端末の中で動いていると、スキルは Codex の `run` を Claude の子の端末として起こします。`hc ls` にはたとえば次のように出ます:

```
t1y   openspec-codex-review        claude-code   Plugins-tatoflam / 1
t3a   cx-s2-add-codex-spec-review  python3       （親 t1y、labels: role=codex-review phase=spec change=add-codex-spec-review round=2）
```

- `hc read cx-s2-add-codex-spec-review` か `hc attach …` で、Codex の出力をその場で見られます（`run` は Codex の出力を標準エラーとログの両方に書きます）
- 結果は写しの横の `result.json` に書かれ、Claude はそこから読みます。読んだら端末は `hc rm` で消します
- 端末を `hc kill` で止める、または親の Claude が終わると、`run` は Codex を止め、その回の失敗として数えます
- 端末の環境が違っても `codex` が見つかり、写しの置き場が prepare と同じになるよう、`PATH` と `TMPDIR` を渡して起こします
- `run` は herder に自分の状態を伝えます（OSC 7501）。Codex を起こす前に `working`（アプリ名 `codex`）、成功したら `done`、失敗・時間切れ・止められた・前提で止まったときは `error` です。herdr のアプリでは Codex の印と、タブと space の状態の印になります（`hc get <端末> --json` の `status` でも見られます）。結果を読んだら端末は消すので、`done` が見えるのは短い間だけです
- 状態を伝えるのは `HC_TERMINAL_ID` があり、標準エラーが端末のときだけです。それ以外では何も出さず、出力は変わりません。Codex の出力に混じった同じ報告は、画面に流す前に取り除くので、Codex が端末の状態を変えることはできません
- herder が無いときは、今までどおり Claude の裏で動きます

## 準備（初回だけ）

0. プラグインを入れる: `/plugin install openspec-review --marketplace tatoflam/Plugins-tatoflam`
1. Codex CLI を入れます。公式の手順は `curl -fsSL https://chatgpt.com/codex/install.sh | sh` です（npm / Homebrew もあります）
2. Codex にログインします（初回の起動で「Sign in with ChatGPT」を選びます。`codex login` というコマンドもあるはずですが、`codex --help` で確かめてください）。ChatGPT のプランの枠で動くので、API の従量課金はかかりません
3. `codex exec --help` で、次の節のフラグが今の版にあるか確かめます

## Codex の呼び方

スナップショットの中で次を実行し、プロンプトは stdin から渡します:

```
codex exec --sandbox workspace-write --ephemeral --output-schema schemas/findings.schema.json -o <tmp>/last-message.json \
  -c default_permissions="openspec_review" -c permissions.openspec_review.extends=":workspace" \
  -c 'permissions.openspec_review.filesystem={"<元の repo>"="deny", "~/repo"="deny", "~/.ssh"="deny", ...}' -
```

- Codex CLI 0.175.0 の `codex exec --help` で、上のフラグがすべてあることを確かめました
- **サンドボックスの読み取りは既定でディスク全体に開いています**（`codex sandbox` で確かめた結果。`~/.ssh` も読めます）。書き込みは作業フォルダと一時フォルダだけで、ネットワークは既定で切れています
- そのため、一時の permission profile で、次のフォルダを**読めなくします**（あるものだけ）:
  - 元の repo、`~/repo`
  - 認証情報: `~/.ssh`・`~/.aws`・`~/.gnupg`・`~/.config`・`~/.netrc`・`~/.git-credentials`・`~/.npmrc`・`~/.pypirc`・`~/.codex`・`~/.claude`・`~/.docker`・`~/.kube`
  - `~/Library`（キーチェーン・ブラウザのデータなど）、シェルの履歴
  - 一時フォルダに残っている、ほかのスナップショット
  - `~/.gitconfig` は外しています（git が読めないと止まるため）
  - 足したいものは `~/.config/openspec-review/deny-read.txt` に 1 行 1 つ書きます
- 禁じていない場所は読めるので、プロンプトでもスナップショットの外を読むことを禁じています
- ネットワークが切れているので、テストに要る依存は、Claude が先にスナップショットの中に入れます
- `--sandbox workspace-write`（実装の検証）と `--sandbox read-only`（仕様の検証）のどちらも、このプロファイルと一緒に指定して動くことを codex 0.175.0 で確かめました
- `run` は、prepare がその repo・変更・段・回のために作った写し（写しの横の `origin.json` で照らす）しか受け付けません

## 送信先の許可リスト

Codex に見せると、その repo のコードと成果物が OpenAI に送られます。そのため、`origin` の URL が許可リストに当たる repo だけを扱います。

- 既定（設定ファイルが無いとき）: GitHub / GitLab の `tatoflam/` の repo だけ
- 変えるには `~/.config/openspec-review/allowed-remotes.txt` に 1 行 1 つの正規表現を書きます（`#` で始まる行は注釈）。ファイルを作ると、既定は使われなくなります

```
# tatoflam 個人
^(git@|https://|ssh://git@)(github\.com|gitlab\.com)[:/]tatoflam/
# 会社の repo は、送ってよいと決めたものだけを個別に足す
```

`.gitignore` で無視されたファイル（`.env` など）はスナップショットに写しません。元の repo 自体も、サンドボックスからは読めなくします（上の節）。

## 試しの結果（tatoflam/notify-cli、2026-12-10）

`notify check`（設定の事前検査）を propose → apply し、Codex に 2 回検証させた。

- 2 回とも verdict fail、指摘は 7 件ずつ（critical と major だけ）。14 件すべて Claude が再現でき、直した（誤検知 0）。tato の指示で上限を 3 に上げて 1 回追加したところ、さらに 6 件（すべて再現・直した）。
- 1 回目は、テストが 26 件すべて通る状態で、シークレットの表示・例外で落ちる設定・実行時との食い違いを見つけた。2 回目は、1 回目の直しの不十分さ（名前らしい形のシークレットが漏れる）を見つけた。
- 学び: 秘密の値の表示のように「伏せ方」を足し続ける直しは、回ごとに抜け道を指摘された。3 回目で「その値を出さない」形に改めた。同じ種類の指摘が 2 回続いたら、直し方の方針を変える。
- 上限を超えて回すときは `prepare`・`run` の両方に `--max-rounds 3` を渡す。
- `--sandbox workspace-write` と読み取り禁止のプロファイル（`-c default_permissions=...`）は一緒に使えた（codex 0.175.0）。
- 既定のモデルは `gpt-6.2-sol`、reasoning effort は `none` だった。強めるなら `--codex-arg=-c --codex-arg='model_reasoning_effort="high"'` を渡す（未検証）。
- ログに「approval: on-request だが exec は承認の求めをすぐ断る」という警告が出る。サンドボックスの外に出る操作が断られるだけなので、そのままでよい。
- ログインは Codex を動かす機械の上で済ませる（`codex login` のブラウザの戻り先は `localhost`）。別の端末のブラウザを使うなら `codex login --device-auth`。

## 費用

- ChatGPT のプラン（Plus / Pro など）でログインしていれば、プランの枠を使います。枠には 5 時間ごとと週ごとの上限があります
- 実装の検証: 1 回の上限は 15 分（`--timeout`）です。1 つの変更につき最大 2 回までです（`--max-rounds`）。
- 仕様の検証: 1 回の上限は 10 分、1 つの変更につき 1 回までです。依存の導入も要らないので、実装の検証より軽く済みます。回数と失敗は実装の検証とは別に数えます。
- どちらも失敗した実行を数え、同じ回の失敗が 2 回になったら止まります
- API キーでログインすると、API の従量課金になります

## 中身

| パス | 役割 |
|---|---|
| `skills/openspec-codex-spec-review/SKILL.md` | 仕様の検証の流れ（選ぶ → prepare → run → 確かめて仕分け → 記録して人に示す → cleanup） |
| `skills/openspec-codex-review/SKILL.md` | 流れ（選ぶ → prepare → 依存 → run → 再現と処置 → 記録 → 再検証 → cleanup） |
| `scripts/codex_review.py` | 機械的な手順（`prepare` / `run` / `cleanup`）。標準ライブラリだけで動きます |
| `schemas/findings.schema.json` | 実装の検証の答えの形 |
| `schemas/spec-findings.schema.json` | 仕様の検証の答えの形（方向・引用・Why との対応） |
| `prompts/adversarial-review.md` | 実装の検証のプロンプト |
| `prompts/spec-review.md` | 仕様の検証のプロンプト |
| `tests/test_codex_review.py` | 偽の `codex` / `openspec` を使ったテスト（`python3 -m unittest discover -s openspec-review/tests`） |
