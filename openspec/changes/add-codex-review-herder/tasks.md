## 1. run の出力・結果・後始末（スクリプト）

- [ ] 1.1 `run` で Codex の出力を行ごとにログのファイルと標準出力の両方に書き、時間の上限は今までどおり守る（D5）。最後の行は結果の JSON のまま。確かめ方: 偽の codex が出した行が標準出力とログの両方にあり、最後の行が JSON であることをテストで確かめる。時間切れのテストが今までどおり通る
- [ ] 1.2 `run` が成功・`refused`・`codex_failed` のどれで終わっても、標準出力と同じ 1 行の JSON を `<写しの親>/result.json` に書く（D4）。確かめ方: 3 通りそれぞれでファイルの中身が標準出力の最後の行と一致することをテストで確かめる。`cleanup` の後にファイルが残らないこと
- [ ] 1.3 `run` の間に SIGTERM・SIGHUP・SIGINT を受けたら、Codex のプロセスグループを止め、その回の失敗を記録し、`codex_failed`（止められた）を結果のファイルと標準出力に書いて終了コード 3 で終わる（D6）。確かめ方: 眠り続ける偽の codex を起こした `run` に SIGTERM を送り、偽の codex のプロセスが残らないこと、失敗が 1 回数えられること、終了コードが 3 であることをテストで確かめる
- [ ] 1.4 ruff と全テストを通す。確かめ方: `ruff check` が空、`python3 -m unittest` がすべて通る

## 2. 手順（スキル）と文書

- [ ] 2.1 `openspec-codex-review` と `openspec-codex-spec-review` の SKILL の `run` の段に、herder があるとき（`hc` があり `HC_TERMINAL_ID` がある）の起こし方（D2）、待ち方と結果の読み方（D3・D4）、端末の片付け（`hc rm`）、名前が重なったときは止まって伝えること、herder が無いときは今までどおりであることを書く。確かめ方: 両方の SKILL に同じ手順が入り、`claude plugin` でスキルが読み込めること
- [ ] 2.2 README に herder での見え方（`hc ls` の例、`hc read` で進み具合を見る）と、PATH・TMPDIR を渡す理由を書き、version を 0.3.0 に上げる（`plugin.json`・`.claude-plugin/marketplace.json`）。確かめ方: README の手順が SKILL と食い違わないこと、2 つの version がそろっていること

## 3. 本物での確かめ

- [ ] 3.1 herder の中のこの Claude（t1y）から、herder の端末で Codex の検証を 1 回動かし、`hc ls` にラベルつきの子の端末が出ること、`hc read` で Codex の出力が見えること、`result.json` から結果を読めること、`hc rm` で端末が消えることを確かめる（途中で止めたときの後始末は、本物の枠を使わず 1.3 のテストで確かめる）。対象は tato と決める（例: add-codex-spec-review の仕様の検証を直した後の 2 回目、または notify-cli の次の変更）。実行の前に費用の見込みを tato に示して OK を取る

## Workflow follow-up

- commit・push（main に直接）
- archive
