# Codex review: add-codex-spec-review

## Spec review 1（2026-12-14、verdict revise）

Codex の要約: read-only での隔離と指摘の仕分けに食い違う指示が残っている。回の数え方と人の承認の範囲が曖昧で、レビューの機能の外にあるリリース・導入の手順が入っている。

実行の確認（task 4.1）: `--sandbox read-only` と `extends = ":read-only"` のプロファイルの併用で動いた（codex 0.175.0、ログに `sandbox: read-only`）。写しの 71 ファイルの shasum は実行の前後で一致し、`git status` も空だった。

| ID | 方向 | 重大度 | 分類 | 場所 | 指摘 | Why との対応 | 仕分け | 理由 |
|---|---|---|---|---|---|---|---|---|
| S1 | missing | critical | contradiction | design.md / Risks | read-only が使えないときに `workspace-write` に戻す逃げ道が、read-only 必須の要件と矛盾する | 「仕様の段階で…直す範囲を先に人が決められる」 | 反映する案 | 引用は 31 行目に実在。併用は今回動いたので、逃げ道を消して「使えなければ止まる」にするだけで範囲は変わらない |
| S2 | missing | critical | contradiction | specs / Scenario: Finding contradicted by the artifacts | 引用が偽の over-scope の指摘は「退ける」と「人が決める」の両方に当たる | 同上 | 反映する案 | 実在（45・57 行目）。SKILL は「まず引用を確かめる」順だが spec に順番が無い。「確かめに残った指摘に上げる規則を当てる」と書くだけ |
| S3 | missing | major | ambiguity | specs / Requirement: Scope decisions go to the human | 「人が決めるまで書き換えない」の承認の範囲が曖昧。SKILL は「示すまで」と弱い | 同上 | 反映する案 | 実在（SKILL 56 行目「tato に示すまでは」）。SKILL を「tato が決めるまで」にそろえ、決定は指摘ごと、決まらないものは直さないと書く |
| S4 | missing | major | ambiguity | specs / Requirement: rounds are bounded | 失敗した実行が回を使うか、やり直せるかが spec に無い | 「実用上の価値の低い指摘…にも直す手間をかけた」 | 反映する案 | ヘルパーは保存された回だけを数え、同じ回の失敗 2 回で止める（`next_round`）。実装の検証と同じ今の動きを spec に書くだけ |
| S5 | missing | major | ambiguity | specs / Scenario: Valid answer is saved | 形の上では critical があっても `ready` を返せる。ヘルパーは食い違いを見ない | 同上 | 人が決める | 実在（プロンプトにだけ規則があり、ヘルパーは `verdict` をそのまま返す）。検査を足すのは要件の追加。推奨: ヘルパーが指摘から verdict を計算し直し、食い違いを結果に書く（回を無駄にしない） |
| S6 | missing | critical | contradiction | specs / Requirement: same send and isolation guards | `run` は写しが置き場の下にあるかだけを見て、どの repo・変更のために作られたかを見ない | 同上 | 人が決める | 実在（`cmd_run` は `WT_ROOT` の下かだけを確かめる）。実装の検証にもある前からの穴で、Claude が prepare の出力を渡す限り起きにくいので重大度は major 相当。推奨: prepare が写しの横に repo・変更・段・回を書き、run が照らす小さな変更を足す |
| S7 | over-scope | major | scope-creep | tasks.md / Workflow follow-up | 「main に直接 push」はレビュー機能の外のリリース手順 | なし | 人が決める（推奨: 退ける） | 追跡されない参考の箇条（schema の指示どおり）で、この repo の進め方を tato が決めたもの。機能の要件ではない |
| S8 | over-scope | minor | unjustified | tasks.md / Workflow follow-up | 次の変更でも使うかの判断は、この変更の検証ではない | なし | 人が決める（推奨: 退ける） | 同じく参考の箇条で、追跡されるタスクではない。archive の前に決めておきたい事柄なので残したい |

人が決めること: 4（S5・S6・S7・S8）。反映する案: 4（S1〜S4、範囲は変えない）。退ける: 0。

### tato の決定（2026-12-14）

| ID | 決定 | 反映 |
|---|---|---|
| S1 | 直す | design の Risks から `workspace-write` への逃げ道を消し、「動かなければ失敗として止まる」に |
| S2 | 直す | spec: 引用と `why_link` を先に確かめ、合わないものは方向にかかわらず退ける。シナリオ「Over-scope finding with a fabricated quote」 |
| S3 | 直す | spec・SKILL: 指摘ごとに人が決めるまで書き換えない。シナリオ「Proposed fix without a decision」 |
| S4 | 直す | spec: 保存された答えだけが回を使い、同じ回の失敗 2 回で止まる。シナリオ「Retry after a failed first attempt」 |
| S5 | 足す | spec の要件と D10: ヘルパーが指摘から verdict を計算し直し、食い違えば `codex_verdict` を返す。テスト追加 |
| S6 | 足す | spec の要件と D11: prepare が `origin.json` を書き、run が repo・変更・段・回を照らす（実装の検証にも効く）。テスト追加 |
| S7 | 退ける | 追跡されない参考の箇条で、この repo の進め方として tato が決めたもの |
| S8 | 退ける | 同じく参考の箇条。archive の前に決める事柄として残す |

## Spec review 2（2026-12-14、verdict revise、`--max-rounds 2` は tato の指示）

Codex の要約: 1 回目の 6 件の決定はすべて計画に反映されている。新たに、引用の確かめが正当な over-scope の指摘を捨てうること、反映する案の承認の手順が欠けていること、run の書き方に上限の引き上げが無いこと、引用できない over-scope を求める記述、herder の変更への依存が見つかった。

実行: herder の子の端末（t3f `cx-s2-add-codex-spec-review`、親 t1y、ラベル role/phase/change/round）で動かし、`hc read` で進み具合が見え、`result.json` から結果を読み、`hc rm` で消した（add-codex-review-herder の task 3.1）。

| ID | 方向 | 重大度 | 分類 | 場所 | 指摘 | Why との対応 | 仕分け | 理由 |
|---|---|---|---|---|---|---|---|---|
| S9 | missing | critical | contradiction | specs / Requirement: Scope decisions go to the human | 「`why_link` が Why にあるか確かめる」を字句どおりに読むと、`why_link: null` の正当な over-scope を退けてしまう | 「仕様の段階で…直す範囲を先に人が決められる」 | 反映する案 | 実在。「`why_link` が null でなければ Why にあるかを確かめる」と書き、null で引用が実在する指摘が人に届くシナリオを足すだけ |
| S10 | missing | major | missing-scenario | tasks.md 3.1 / SKILL 5 | 指摘ごとの承認（S3）を入れたのに、SKILL の手順は「人が決める」だけを示し、「反映する案」の承認を求める段が無い | 同上 | 反映する案 | 実在（SKILL 98 行目）。手順に「反映する案も 1 件ずつ示して可否をもらう」を足すだけ（S3 の決定の続き） |
| S11 | missing | critical | contradiction | design D5 / SKILL 3 | `--max-rounds` を prepare だけに書いていて、run の書き方に無い。そのまま従うと 2 回目の run が断られる | 同上 | 反映する案 | 実在。今回は手で両方に付けて回した。上限の引き上げは prepare と run の両方に付けると書くだけ |
| S12 | over-scope | minor | scope-creep | design D6 | Why に結びつかない新しい要件は「over-scope 側で扱う」とあるが、計画に無いものは引用できない | なし | 人が決める（推奨: 直す） | 実在。プロンプトは既に「計画にあるものだけ over-scope、無いものは報告しない」と書いていて、D6 の言い方だけがずれている |
| S13 | over-scope | minor | scope-creep | tasks.md 5.4 | 2 回目の仕様の検証のタスクが herder の端末と別の変更のタスクに依存している | なし | 人が決める（推奨: 直す） | 実在。5.4 は記録の確認だけを条件にし、端末の選び方は任意にして、herder の条件は add-codex-review-herder 側に置く |

人が決めること: 2（S12・S13）。反映する案: 3（S9〜S11、範囲は変えない。S3 の決定により、直すのは tato の可否の後）。退ける: 0。

### tato の決定（2026-12-14）: S9〜S13 すべて推奨どおり直す

| ID | 反映 |
|---|---|
| S9 | spec・SKILL: `why_link` が null でなければ Why にあるかを確かめ、null だけでは退けない。シナリオ「Over-scope finding with an exact quote and no Why link」 |
| S10 | SKILL: 反映する案も 1 件ずつ示して可否をもらう。シナリオ「Review with only proposed fixes」 |
| S11 | design D5・両 SKILL: `--max-rounds` は prepare と run の両方に付ける |
| S12 | design D6: 結びつかない要件は提案しない。over-scope は計画にあって引用できるものだけ |
| S13 | tasks 5.4: 端末の選び方は任意。herder の条件は add-codex-review-herder 側 |
