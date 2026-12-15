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

## Round 2（2026-12-15、base 4bd6ea0、verdict fail）

Codex の要約: 1 回目の回帰のテストは通り、repo の設定での ruff も通る。さらに試したところ、新しい止めるときの片付けに 3 つの穴が見つかった。並行する別の検証の記録を消してしまう競合、数えられない「止められた」実行、そして working を出す時機がテストで確かめられていないこと。

| ID | 重大度 | 分類 | 場所 | 指摘 | 処置 | 根拠 |
|---|---|---|---|---|---|---|
| F1 | critical | edge-case | openspec-review/scripts/codex_review.py:589 | 答えを確かめている途中で止められた run が、同じ回のファイル名を無条件に消す。そのため、並行して成功した別の検証の答えまで消える | 直した | Codex の repro を元の作業ツリーで走らせた。直す前は `False`（消えた）、直した後は `True`（残る）。答えは一時ファイルに書いてから `os.replace` で置くようにし、止められても消すのは自分の一時ファイルだけにした。テスト `test_stopped_run_keeps_another_runs_answer` と、書き直した `test_stop_while_recording_reports_error_and_counts_failure` を足した |
| F2 | major | silent-failure | openspec-review/scripts/codex_review.py:643 | Codex が終わったあと、出力を読む thread を待っている間に止められると、失敗として数えられない（回数の上限をすり抜けられる） | 直した | repro を走らせた。直す前は `failures.jsonl` が無かった（`[]`）。直した後は 1 件数えられる。thread を待つところで止められたら、Codex のプロセスグループを止めて CodexFailed にする。`cmd_run` でも、Codex を起こしたあとに止められたものはすべて失敗として数える。テスト `test_stop_after_codex_exits_counts_failure` を足した |
| F3 | major | missing-test | openspec-review/tests/test_codex_review.py:784 | テストは報告の並びしか見ておらず、working が Codex より前に出たかを確かめていない | 直した | repro（spec の段だけ working を Codex のあとに出す変異）を走らせた。直す前はすべて通った。直した後は `test_spec_review_reports_working_then_done` が落ちる。成功のテスト 2 件で、working の報告が Codex の最初の出力より前にあることを確かめる |

2 回目で上限に達したので、3 回目は回していない。2 回目の指摘はすべて直した。直したあとは、手元で Codex の repro 3 件、unittest 58 件、ruff（repo の設定）を確かめた。

残り: critical 0 / major 0（tato に相談するもの: なし）。ただし、2 回目の修正は Codex がまだ見ていない。
