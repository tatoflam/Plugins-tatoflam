## Context

`codex_review.py run` は `codex exec` を `subprocess.Popen` で起こし、出力をすべて `<写しの親>/codex.log` に書き、最後に 1 行の JSON を標準出力に出す。Claude はこれを Bash の `run_in_background` で走らせ、終わりの通知を受けて標準出力を読む。Codex は `start_new_session=True` で別のプロセスグループになっていて、時間切れのときだけ `os.killpg` で止める。

herder（herdr-core、`hc`）は端末を親子で管理する。`hc run --bg --name <n> --label k=v` で子の端末を起こし、`hc wait <t>` で終わりを待ち（既定 180 秒で一度戻る）、`hc read` で画面と履歴を読み、`hc rm` で終わった端末を消す。子は既定で親が終わると一緒に終わり、終わると親に知らせの文が打ち込まれる（`--no-notify` で止められる）。テンプレートは今は 1 つも無い。Claude はこの repo では `t1y`（名前 openspec-codex-review）として動いている。

## Goals / Non-Goals

**Goals:**
- `hc ls` で、どの Claude の下で、どの変更の、どの段の、何回目の Codex が動いているか分かる
- 動いている Codex の出力を `hc read` / `hc attach` で横から見られる
- 端末を止めても Codex が残らない

**Non-Goals:**
- Codex を対話の形で動かすこと（`codex` の TUI を herder に置くこと）。答えの形を JSON Schema で縛る `codex exec` のままにする
- Claude の確かめる作業を別の Claude の端末に分けること
- herder のテンプレートを作ること（`~/.config/herdr-core/templates/` は利用者の設定で、このプラグインの外）

## Decisions

**D1 herder で起こすのは `run` の段だけ。** `prepare`・`cleanup` は数秒で終わり、見せる意味が薄い。起こし方は SKILL に書く（スクリプトは herder を知らない）。理由: スクリプトを herder に依存させず、herder が無い環境のテストを今のまま保てる。代わりの案として、スクリプトが自分で `hc run` を呼ぶ形も考えたが、`hc` の失敗の扱いと親の決め方がスクリプトに入り込むので採らない。

**D2 起こし方。** SKILL の手順:

```bash
hc run --bg --no-notify --name <名前> --cwd <repo> \
  --label role=codex-review --label phase=<code|spec> --label change=<変更名> --label round=<n> \
  -- env PATH="$PATH" TMPDIR="$TMPDIR" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/codex_review.py" run <repo> <change> --worktree <wt> --phase <phase> [--base <base>]
```

- 名前は `cx-<c|s><n>-<変更名>` を 32 文字で切る（例 `cx-s1-add-codex-spec-review`）。herder の決まりの文字（`a-z 0-9 - _`）以外は `-` に置き換える。変更名は kebab-case なのでふつうは置き換えは起きない
- `herdr.space` は親の端末のラベルを引き継ぎ、`herdr.tab` を `cx-<c|s><n>` にする。herdr のアプリのウィンドウはこの 2 つのラベルで端末を並べるので、無いと `hc ls` には出てもウィンドウに出ない（2 回目の試しで big-chief が気づいた）。親に `herdr.space` が無ければ付けない
- `--no-notify`: 終わりは `hc wait` で受けるので、親（Claude）の入力に知らせの文を打ち込ませない
- `env PATH="$PATH" TMPDIR="$TMPDIR"`: herder の端末の環境が Claude の Bash と違っても、`codex`（`~/.local/bin`）と `openspec` が見つかり、写しの置き場が prepare と同じになるようにする
- 親は既定（起こした Claude の端末）のまま。`--outlive-parent` は付けない。Claude が終われば Codex も止まり、D5 の後始末が走る

**D3 終わりの待ち方。** Claude は Bash の `run_in_background` で `hc wait <名前> --timeout <段の上限 + 60>` を走らせ、終わりの通知を待つ。`reason: timeout` や `reason: message`（他の端末からの連絡）で戻ったら、`result.json` がまだ無いことを確かめて、もう一度 wait する。結果は D4 のファイルから読み、読んだら `hc rm <名前>` で端末を消す。画面の文字は人が見るためのもので、Claude は結果の判断に使わない。

**D4 結果のファイル。** `run` は、標準出力に出すのと同じ 1 行の JSON（成功・`refused`・`codex_failed`）を `<写しの親>/result.json` にも書く。写しの親は `cleanup` で消えるので、結果は片付けまで残り、その後は残らない。保存される `round-<n>.json` / `spec-round-<n>.json` が記録の正であることは変わらない。代わりの案として `--result-file` の引数で場所を渡す形も考えたが、置き場は prepare が決めた写しの親で十分で、引数を増やす理由が無い。

**D5 出力を画面とログの両方に出す。** Codex の出力を pipe で受け、別のスレッドで行ごとにログのファイルと**標準エラー**に書く。時間の上限は今までどおり守る（本体は `wait(timeout)` で待つ）。標準エラーにしたのは、標準出力を結果の 1 行の JSON だけに保つため（herder を使わないときも、Claude は標準出力の 1 行か D4 のファイルだけを読めばよい）。端末の画面には標準エラーも出るので、herder では進み具合が見える。

**D6 止められたときの後始末。** `run` の間は SIGTERM・SIGHUP・SIGINT を受けたら、Codex のプロセスグループに SIGKILL を送り、その回の失敗を `failures.jsonl`（spec は `spec-failures.jsonl`）に記録し、`codex_failed`（理由「止められました」）を D4 のファイルと標準出力に書いて終了コード 3 で終わる。止められた実行を失敗に数えるのは、時間切れと同じく「同じ回の失敗 2 回で止める」の上限を効かせるため。

## Risks / Trade-offs

- [herder の端末で PATH や TMPDIR が違い、`codex` や写しが見つからない] → D2 で PATH と TMPDIR の両方を渡す。写しの置き場は Python の `tempfile.gettempdir()` から決まるので、TMPDIR が違うと prepare と run で置き場が食い違い、`--worktree` の検査で拒まれる
- [Codex の出力に、写しの中のファイルの中身（秘密に当たるものを含みうる）が流れ、herder の画面の履歴に残る] → 今もログのファイルには同じものが残っている。写しには元の repo の作業ツリーしか入らず、認証情報のフォルダは読めない。画面の履歴は `hc rm` で端末と一緒に消える
- [`hc wait` は既定で 180 秒ごとに戻る] → D3 で `--timeout` を段の上限より長くし、戻ったら待ち直す
- [名前が他の生きている端末と重なる（同じ変更の同じ回を前の失敗の後にやり直す）] → 失敗した端末は D3 で `hc rm` してから次を起こす。重なって `hc run` が失敗したら、その旨を tato に伝えて止まる（勝手に名前を変えない）
- [スレッドで出力を読むことで、時間切れの扱いが変わる] → 時間切れ・止められたとき・正常終了のテストを足す（偽の codex で確かめる）

## Migration Plan

プラグインの version を 0.3.0 に上げる。herder が無い環境の動きは変わらないので、移行の手順は無い。戻すときは 0.2.0 に戻せばよい（記録の形は変わらない）。
