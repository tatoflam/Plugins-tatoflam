# Codex review: add-codex-review-agent-status

## Round 1（2026-12-15、base 4bd6ea0、verdict fail）

Codex の要約: ふつうの状態の移り変わりと OSC の取り除きは、新しい PTY のテストで動いている。ただし、Codex が答えたあと記録の途中で SIGTERM を受けると、最後の報告が working のまま終わる。また、仕様の検証の段で working を出さないように変えても、新しいテスト 8 件はすべて通ってしまう。

| ID | 重大度 | 分類 | 場所 | 指摘 | 処置 | 根拠 |
|---|---|---|---|---|---|---|
| F1 | critical | spec-mismatch | openspec-review/scripts/codex_review.py:585 | Codex が答えたあと、答えを読んで保存している間に SIGTERM/SIGHUP を受けると、止めるための処理がもう外れているため、error を出さずに終わる | 直した | Codex の repro を元の作業ツリーで走らせた。直す前は `-15 ['state=working:app=codex']`、直した後は `3 ['state=working:app=codex', 'state=error:app=codex']`。止めるための処理を `main` で `run` の間ずっと置くようにし、記録の途中で止まったら書きかけの答えを消して失敗を 1 回数える。回帰のテスト `test_stop_while_recording_reports_error_and_counts_failure` を足した |
| F2 | major | missing-test | openspec-review/tests/test_codex_review.py:731 | 仕様の検証の段が成功して working と done を出すことを、PTY で確かめるテストが無い | 直した | Codex の変異の試し（spec の段では working を出さない）を元の作業ツリーで走らせた。直す前は 8 件すべて通った。`test_spec_review_reports_working_then_done` を足したあとは、この変異でテストが落ちる |

検証の途中で見つけたもの（Codex の指摘ではない）:

- 両方の SKILL の手引きにある `${SPACE:+--label … --label …}` は、zsh では 1 語のままになる。そのため `hc run` が `cannot start "--label herdr.space=…"` で失敗した。配列（`HERDR=(…)` と `"${HERDR[@]}"`）に変え、zsh と bash の両方で語に分かれることを確かめた。

Codex が触れた点のうち、退けたもの:

- 「ruff が 21 件」は、設定ファイルを渡さずに走らせた結果。repo の流儀（`--config dev-standards/scripts/ruff.toml`）では 0 件。
- RealSandbox の 1 件の失敗は、Codex のサンドボックスの中で `sandbox-exec` が使えないためで、手元では通る。

残り: critical 0 / major 0（tato に相談するもの: なし）
