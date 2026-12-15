# Design

## Context

- `run` の段は、SKILL の手順で `hc run --bg … -- env PATH=… TMPDIR=… python3 codex_review.py run …` として herder の子の端末で動く。この端末のエラー出力は TTY で、`HC_TERMINAL_ID` も受け継いでいる（2026-12-15 に確かめた）。
- Codex の出力は `_tee` を通る。生の行はログのファイルに書き、`_printable` で ESC の列と C0・C1 の制御文字を除いたものをエラー出力に流している。
- herder の OSC 7501 の形は、2026-12-15 の試しで次のように確かめた。
  - 形は `ESC ] 7501 ; state=<s>:app=<name> BEL` で、項目の区切りは `:`。`state` は idle / working / done / blocked / error。
  - `hc get` の `status` に `{state, app}` が入る。
  - herdr のアプリは、エージェント自身の報告を優先して印を決める。同梱の印には `codex.svg` がある。
- 結果は、`main` が標準出力の 1 行と `result.json` に書く。

## Goals / Non-Goals

**Goals:**
- herder の中では、Codex が動いている間に working、終わったら done か error が出るようにする。
- herder の外では、出力を 1 バイトも変えない。

**Non-Goals:**
- `progress=` を出すこと。Codex の進み具合は分からない。
- `blocked` を出すこと。`run` は人の入力を待たない。
- OSC 0 の見出しや、タブの名前の印。
- herdr の `programs.json` や、tato の設定を変えること。
- アプリの画面での見た目を自動で試すこと。最後に目で確かめるだけにする。

## Decisions

### 1. 出す条件は「`HC_TERMINAL_ID` があり、かつエラー出力が TTY」

TTY であることだけを条件にすると、herder 以外の端末（普通のターミナルで tato が手で動かす場合など）にも知らない OSC を送ることになる。多くの端末は知らない OSC を捨てるが、表示が崩れるものもありうる。逆に `HC_TERMINAL_ID` だけを条件にすると、テストや CI でエラー出力をファイルへ回したときに、ファイルに制御の列が混じる。そこで両方を求める。

- 他の案: `--agent-status` のような引数で明示する。SKILL の起こし方を変える手間が増え、引数を付け忘れれば印が出ない。自動で決める方が漏れが少ないので採らない。

### 2. 書く先はエラー出力

標準出力は 1 行の JSON の契約なので汚さない。Codex の進み具合もエラー出力に流しているので、herder の端末の画面と同じ先になる。報告の直後に `flush` する。

### 3. working は Codex を起こす直前、done と error は `main` の終わりで出す

- working は `cmd_run` の中で、前提の確かめ（許可リスト、回数、origin）がすべて通ったあと、Codex を起こす直前に出す。前提で止まった場合は working を出さずに error だけを出す。
- 終わりの状態は `main` で決める。結果を `result.json` に書いたあとに、終了コード 0 なら done、それ以外なら error を出す。こうすると、成功、`codex_failed`、`refused` のどれでも 1 か所で決まり、報告と結果のファイルの食い違いが起きない。
- 思わぬ例外で落ちる場合に備えて、`run` の本体を `try/finally` で包み、done を出せずに抜けるときは error を出す。シグナルで止められた場合は、今は `Stopped` から `CodexFailed` になるので、この道で error になる。

### 4. 報告の文字列は固定にする

報告の中身は `state=<固定の語>:app=codex` だけにする。変更名やメッセージは入れない。こうすれば、外から来た文字列が OSC の中に入ることはなく、`_printable` のような取り除きも要らない。

### 5. Codex の出力からの OSC 7501 は今の `_printable` で取り除かれる

`_ESCAPES` は `ESC ]` から BEL または ST までをすべて取り除くので、OSC 7501 も含まれる。新しい処理は足さず、テストで取り除かれることを確かめるだけにする。

## Risks / Trade-offs

- [`done` の印がすぐ消える] SKILL は結果を読んだら `hc rm` で端末を消す。そのため、done の印が見えるのは短い間だけになる。→ これで受け入れる。終わったことは Claude が結果を報告して伝えるので、印の役目は「動いている間に Codex だと分かること」が主になる。
- [終わったあとは状態が残らない] 2026-12-15 に `hc events` で確かめた。成功した run では、`status` が working → done と流れ、続いて `turn`（done）が出る。そのあと端末が終わると、herder が `status` を null に戻す。そのため `hc get` では、終わったあとの done や error は見えない。→ 印の役目は「動いている間に Codex だと分かること」なので受け入れる。done と error は events を見るもの（herdr のアプリなど）に届く。
- [アプリの見た目を目で確かめていない] `hc get` の `status` は確かめたが、アプリの画面の印とタブの状態はまだ見ていない。→ tasks の最後に、tato に画面を確かめてもらう項目を置く。
- [herder の版が上がって形が変わる] `hc` 0.1.20 で確かめた形に依っている。→ 形が通らなくても、herder は報告を捨てるだけで、検証の結果には響かない。
