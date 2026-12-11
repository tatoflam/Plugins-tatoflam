# openspec-codex-review Specification

## Purpose

OpenSpec の変更を、実装した Claude とは別のモデル（Codex）が敵対的に検証し、その指摘を Claude が再現したうえで反映するまでの振る舞いを定める。

## Requirements

### Requirement: Structural validation gates the review
Codex を呼ぶ前に、その変更に対して `openspec validate <change> --strict` を走らせなければならない（MUST）。失敗した場合は Codex を呼ばず、validate の指摘をそのまま返して止まる。

#### Scenario: Strict validation fails
- **WHEN** 変更 `foo` に対して `openspec validate foo --strict` が失敗する
- **THEN** Codex は呼ばれず、validate の出力が返され、OpenAI には何も送られない

#### Scenario: Strict validation passes
- **WHEN** `openspec validate foo --strict` が成功する
- **THEN** 次の段（送信先の確認）に進む

### Requirement: Only allow-listed repositories are sent to Codex
Codex を呼ぶ前に、対象の repo の `origin` の URL を許可リストと照らさなければならない（MUST）。許可リストは利用者の設定ファイルで変えられ、設定が無いときは GitHub / GitLab の `tatoflam` の repo だけを許す。`origin` が無い repo と、どのパターンにも当たらない repo では止まり、何も送らない。

#### Scenario: Company repository is refused by default
- **WHEN** `origin` が `git@github.com:meguruit/MeguruInvoice.git` で、許可リストの設定が無い
- **THEN** 検証は始まらず、許可リストに無いことと設定ファイルの場所が示される

#### Scenario: Personal repository is allowed by default
- **WHEN** `origin` が `https://github.com/tatoflam/notify-cli.git` で、許可リストの設定が無い
- **THEN** 検証に進む

#### Scenario: Repository without origin is refused
- **WHEN** repo に `origin` が無い
- **THEN** 検証は始まらない

### Requirement: Codex runs in a disposable snapshot of the working tree
Codex は、作業ツリーのいまの状態を写した使い捨てのスナップショット（元の repo に依存しない clone）の中だけで動かなければならない（MUST）。Codex が走らせるコマンドからは、元の repo、`~/repo` の下の他の repo、認証情報のフォルダ（`~/.ssh`・`~/.config`・`~/.codex` など）を読めないようにしなければならない（MUST）。写しには HEAD・未コミットの変更・無視されていない未追跡のファイルを含め、`.gitignore` で無視されたファイル（`.env` など）は含めない。サンドボックスは workspace-write とし、danger-full-access は使わない。元の作業ツリーとブランチは変えず、検証が終わったら（失敗しても）worktree を消す。

#### Scenario: Uncommitted work is reviewed
- **WHEN** apply の変更がまだコミットされていない
- **THEN** Codex が見るスナップショットにはその変更が入っている

#### Scenario: Ignored secrets are not copied
- **WHEN** 元の作業ツリーに `.gitignore` で無視された `.env` がある
- **THEN** スナップショットに `.env` は無い

#### Scenario: Original repository is unreadable from the sandbox
- **WHEN** Codex のコマンドが元の repo のファイル（たとえば `.env`）を読もうとする
- **THEN** サンドボックスが拒み、スナップショットの中のファイルと `git diff` は使える

#### Scenario: Committed and pushed change is still reviewed
- **WHEN** propose と apply がどちらも main に commit・push 済みで、未コミットの変更が無い
- **THEN** Codex が見る差分は、変更のフォルダを最初に足した commit の前からの差分であり、空ではない

#### Scenario: Empty diff is refused
- **WHEN** base からスナップショットの HEAD までの差分が空
- **THEN** Codex は呼ばれず、base を指定し直すよう示される

#### Scenario: Original tree is untouched
- **WHEN** Codex がスナップショットの中でファイルを書き換える
- **THEN** 元の作業ツリーのファイル・インデックス・ブランチは変わらない

### Requirement: Findings follow a fixed schema with evidence
Codex の最終の答えは JSON Schema で縛り、全体の判定（pass / fail）と指摘の一覧を持たなければならない（MUST）。各指摘は、重大度（critical / major / minor）、分類（spec-mismatch / missing-test / edge-case / security / silent-failure / other）、場所、主張、根拠（実行したコマンドとその出力）、再現手順、確度を持つ。答えがこの形に合わないか、時間の上限を超えた場合は、その回を失敗として扱い、指摘があったことにはしない。

#### Scenario: Valid findings are saved
- **WHEN** Codex が形に合う答えを返す
- **THEN** その答えが変更のフォルダの `codex-review/round-<n>.json` に保存される

#### Scenario: Malformed answer
- **WHEN** Codex の答えが JSON として読めないか、必須の項目が欠けている
- **THEN** その回は失敗として報告され、`round-<n>.json` は作られない

#### Scenario: Timeout
- **WHEN** Codex が時間の上限（既定 15 分）を超える
- **THEN** Codex のプロセスは止められ、その回は失敗として報告される

### Requirement: Claude reproduces before acting on a finding
Claude は Codex の指摘を鵜呑みにしてはならない（MUST NOT）。指摘ごとに自分の手元で再現を試み、処置を「直した」「退けた（理由つき）」「再現できなかった（試したこと）」のいずれかとして `codex-review.md` に記録しなければならない（MUST）。

#### Scenario: Finding reproduced
- **WHEN** 指摘の再現手順を Claude が走らせて、主張どおりに失敗する
- **THEN** Claude が直し、処置を「直した」として記録する

#### Scenario: Finding not reproduced
- **WHEN** 再現手順を走らせても主張どおりにならない
- **THEN** Claude は直さず、試したことを添えて「再現できなかった」と記録する

### Requirement: Review rounds are bounded
1 つの変更につき、Codex の検証は既定で 2 回までとしなければならない（MUST）。2 回目の後に critical か major の指摘が「直した」以外の処置で残っていれば、Claude はそれ以上回さず、残りを tato に示して判断を仰ぐ。失敗した実行（時間切れ・形の崩れ）も数え、同じ回の失敗が 2 回になったらそれ以上やり直さない。

#### Scenario: Third round is refused
- **WHEN** 同じ変更で 3 回目の検証を求める
- **THEN** 検証は始まらず、上限に達したことが示される

#### Scenario: Repeated failures stop retries
- **WHEN** 同じ回の実行が 2 回失敗している
- **THEN** 3 回目の実行は始まらず、tato に判断を仰ぐよう示される

### Requirement: The review is optional and leaves archive unchanged
この検証は任意であり、`openspec archive` の動きを変えてはならない（MUST NOT）。他の repo の `.claude/` や OpenSpec が生成したファイルを書き換えずに使えなければならない。

#### Scenario: Used without changing the target repository's tooling
- **WHEN** プラグインを入れた Claude Code で、OpenSpec を使う repo の変更を検証する
- **THEN** その repo で書き換わるのは `openspec/changes/<change>/` の下の検証の記録と、指摘を直したファイルだけである

### Requirement: Missing Codex stops with guidance
Codex CLI が見つからない場合は、他のモデルで代わりに検証してはならず（MUST NOT）、インストールとログインの手順を示して止まらなければならない。

#### Scenario: Codex not installed
- **WHEN** `codex` が PATH に無い
- **THEN** 検証は始まらず、インストールとログインの手順が示される
