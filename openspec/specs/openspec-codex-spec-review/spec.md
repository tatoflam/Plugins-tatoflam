# openspec-codex-spec-review Specification

## Purpose

OpenSpec の変更の計画（proposal / specs / design / tasks）を、実装の前に別のモデル（Codex）が「足りない」と「作りすぎ」の両面から検証し、範囲の判断を人に渡すまでの振る舞いを定める。

## Requirements

### Requirement: Spec review uses the same send and isolation guards as the code review
仕様の検証は、実装の検証と同じく、`openspec validate <change> --strict` が通った変更だけを、許可リストにある repo からだけ、使い捨ての写しの中で Codex に渡さなければならない（SHALL）。元の repo と読み取り禁止の場所は、写しの中から読めてはならない（MUST NOT）。

`run` は、`prepare` が同じ repo・同じ変更・同じ段・同じ回のために作った写しだけを受け付けなければならない（MUST）。

#### Scenario: Snapshot prepared for another change
- **WHEN** 別の変更（または別の段・別の回）のために作られた写しを `run` に渡す
- **THEN** Codex を呼ばずに止まる

#### Scenario: Strict validation fails
- **WHEN** 対象の変更が `openspec validate --strict` に通らない
- **THEN** Codex を呼ばずに止まり、検証のエラーを示す

#### Scenario: Repository not on the allow-list
- **WHEN** origin が許可リストに無い repo で仕様の検証を始める
- **THEN** Codex を呼ばずに止まる

#### Scenario: Uncommitted planning artifacts are reviewed
- **WHEN** proposal / specs / design / tasks が commit されていない
- **THEN** 写しにはその作業中の内容が入り、Codex はそれを検証する

### Requirement: Spec review does not run code
仕様の検証で、Codex は読むことだけをし、テストやコードを動かしたり、写しを書き換えたりしてはならない（MUST NOT）。Codex は読み取り専用のサンドボックスで動かさなければならない（SHALL）。

#### Scenario: Codex runs read-only
- **WHEN** 仕様の検証で Codex を呼ぶ
- **THEN** サンドボックスは読み取り専用で、写しの中のファイルは検証の前後で変わらない

### Requirement: Findings cover both missing and over-scoped requirements
Codex の答えは決まった形でなければならない（SHALL）。各指摘は、方向（`missing` か `over-scope`）、分類（漏れているシナリオ・曖昧・矛盾・テストできない・Why に結びつかない・範囲の広げすぎ・その他）、対象の成果物と見出し、成果物からの引用、対応する proposal の Why の文（無ければ無いこと）、重大度、確信度を持たなければならない（MUST）。形に合わない答えは保存してはならない（MUST NOT）。全体の判定は、critical か major の指摘が 1 つでもあれば `revise`、無ければ `ready` とする。ヘルパーは判定を指摘から計算し直して返さなければならず（MUST）、Codex の判定と違うときはそのことも返さなければならない（MUST）。

#### Scenario: Valid answer is saved
- **WHEN** Codex の答えが形に合う
- **THEN** 変更のフォルダの `codex-review/spec-round-<n>.json` に保存され、方向ごとの件数が示される

#### Scenario: Verdict inconsistent with findings
- **WHEN** Codex が major の指摘を含めたまま `ready` と答える
- **THEN** 答えは保存され、返る判定は `revise` になり、Codex の判定と食い違ったことが示される

#### Scenario: Malformed answer
- **WHEN** Codex の答えが形に合わない
- **THEN** 保存せず、失敗として記録する

#### Scenario: Finding without a quote
- **WHEN** 指摘に成果物からの引用が無い
- **THEN** 形に合わない答えとして扱う

### Requirement: Scope decisions go to the human
Claude は各指摘について、まず引用が示された成果物の場所にあるか、`why_link` が null でなければその文が proposal の Why にあるかを確かめなければならない（SHALL）。`why_link` が null なのは「Why に結びつく文が無い」という主張なので、それだけで退けてはならない（MUST NOT）。合わない指摘は、方向にかかわらず「退ける」とし、理由を記録する。確かめに残った指摘を「反映する案」「退ける」「人が決める」のどれかに分け、理由とともに記録しなければならない（SHALL）。確かめに残った `over-scope` の指摘と、要件を足す `missing` の指摘は「人が決める」にしなければならない（MUST）。Claude は、人が指摘ごとに決めるまで成果物を書き換えてはならず（MUST NOT）、案を示しただけでは決まったことにならない。人が決めなかった指摘に当たる箇所は直さない。

#### Scenario: Over-scope finding
- **WHEN** Codex が「この要件は Why に結びつかない」と指摘する
- **THEN** Claude はそれを「人が決める」に分けて示し、要件を消すかどうかは人が決める

#### Scenario: Missing scenario that adds a requirement
- **WHEN** Codex が、新しい要件を足さないと埋まらない漏れを指摘する
- **THEN** Claude はそれを「人が決める」に分け、人の決定の後に成果物を直す

#### Scenario: Finding contradicted by the artifacts
- **WHEN** 引用や指摘が成果物の実際の記述と合わない
- **THEN** Claude は「退ける」とし、成果物の該当箇所を理由として記録する

#### Scenario: Over-scope finding with a fabricated quote
- **WHEN** `over-scope` の指摘の引用が成果物のどこにも無い
- **THEN** Claude は人に上げずに「退ける」とし、引用が見つからないことを理由として記録する

#### Scenario: Over-scope finding with an exact quote and no Why link
- **WHEN** `over-scope` の指摘の引用は成果物に実在し、`why_link` が null である
- **THEN** Claude はそれを退けず、「人が決める」に分けて示す

#### Scenario: Proposed fix without a decision
- **WHEN** Claude が「反映する案」を示したが、人がその指摘について決めていない
- **THEN** Claude はその箇所を書き換えない

#### Scenario: Review with only proposed fixes
- **WHEN** 検証の指摘がすべて「反映する案」か「退ける」である
- **THEN** Claude は「反映する案」を 1 件ずつ人に示して可否をもらい、可となったものだけを直す

### Requirement: Spec review rounds are bounded and counted separately
仕様の検証は、既定で変更ごとに 1 回までとしなければならない（SHALL）。上限は明示の指定でだけ上げられる。回を使うのは、形に合って保存された答えだけとする。失敗した実行（時間切れ・形の崩れ・止められた実行）は回を使わず、同じ回としてやり直せるが、同じ回の失敗が 2 回になったらそれ以上やり直してはならない（MUST NOT）。仕様の検証の回数と失敗は、実装の検証の回数に数えてはならない（MUST NOT）。

#### Scenario: Second spec review is refused by default
- **WHEN** `spec-round-1.json` がある変更で、上限を上げずに仕様の検証を始める
- **THEN** Codex を呼ばずに止まる

#### Scenario: Retry after a failed first attempt
- **WHEN** 仕様の検証の 1 回目が時間切れで失敗した
- **THEN** もう一度 1 回目として始められ、同じ回の失敗が 2 回になったら Codex を呼ばずに止まる

#### Scenario: Code review after a spec review
- **WHEN** 仕様の検証を 1 回した変更で、実装の検証を始める
- **THEN** 実装の検証は 1 回目として始まる

### Requirement: Spec review is optional
仕様の検証は任意でなければならない（SHALL）。しなくても、apply・実装の検証・archive は今までどおり使えなければならない（MUST）。

#### Scenario: Apply without a spec review
- **WHEN** 仕様の検証をせずに apply と実装の検証をする
- **THEN** どちらも今までどおり動く
