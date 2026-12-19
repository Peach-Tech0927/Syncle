# データベース設計

対面活動自動化 bot は運営メンバーの参加可能日を集め、日程が決まった活動を月間一覧に掲載するためのアプリです。Cloudflare D1 には日程調整の回答、掲載済みの予定、共有カレンダーと通知の処理状況を保存します。日程調整の一覧、受付準備、受付開始の API は実装済みで、回答、集計、掲載の API は Swagger UI に仕様案として掲載しています。 [API 仕様案](../src/planned_api.py) · [初回マイグレーション](../migrations/0001_initial.sql)

## 回答受付から活動掲載まで

### 回答受付の開始

`POST /api/scheduling` では対象月の調整回、候補日時、受付開始時点の回答対象者をまとめて登録します。回答対象者は、受付開始時点で `access_scheduling` が `1` の運営メンバー全員です。調整回は月に1件、候補日時は日本時間で1日1枠です。タイトルと2つの締切（対象月の前月19日 23:59:59 の回答締切、前月20日 23:59:59 の自動調整期限）はサーバーが設定し、受付開始後も同じ候補日時で回答を集めます。締切と既存の調整回 ID は `GET /api/scheduling/setup` で取得できます。

運営メンバーは Worker が検証した Cloudflare Access の認証情報で特定します。`GET /api/me` は本人のメールアドレスと日程調整の権限を返す仕様です。

### 回答の保存

`PUT /api/scheduling/{cycle_id}/my-response` は、調整回ごとに回答者1人につき1件の回答を保存し、参加できる候補日を選択行として登録する API です。全日程に参加できない人が回答した場合も回答行はあり、選択行が0件なので `available_candidate_ids` は `[]` になります。未回答の場合は回答行がなく、調整回の詳細にある `my_response` は `null` です。

受付開始時点の回答対象者数が `progress.total`、回答行の件数が `progress.submitted` です。複合外部キーで、同じ調整回の回答対象者と候補日に参照先を限定します。

### 集計と掲載

調整回の状態は `collecting`（受付中）から `processing`（集計中）に進みます。集計後の状態は、掲載できる候補日があれば `aggregated`、0件なら `no_match` です。掲載できる候補日については ID と参加可能人数を集計結果に保存します。`no_match` の場合に調整回の詳細 API が返す理由は `no_eligible_candidate` です。

`GET /api/organizer/activity-candidates` は候補日ごとの掲載状況を返します。掲載済みなら `registration_status` は `registered` で、`activity_id` には予定 ID が入ります。未掲載なら `unregistered` で、`activity_id` は `null` です。

`POST /api/organizer/activities` で対面活動を掲載する場合は、集計結果にある `(cycle_id, candidate_id)` を参照し、候補日の日時を開催日時に使います。この組の一意制約が同じ候補日の二重掲載を防ぎます。イベントは入力された開催日と時刻を使います。イベントや候補日を経由しない事前登録の対面活動では両方の列を `NULL` にできます。

## 月間一覧と掲載後の処理

開催日は予定と別のテーブルに保存するため、複数日や月をまたぐイベントも同じ予定 ID で扱えます。月間一覧の `GET /api/activities` は日本時間でその月に開催日がある予定を1件ずつ返し、活動詳細の `GET /api/activities/{activity_id}` は予定の全開催日を返します。月間一覧の注記は `calendar_notes` から日付で取得します。学年暦から取り込んだ学校関係の予定（`school_events`）も同じ注記として返し、`category: "school"` と祝日名などの `description` を付けます。

共有カレンダーの登録状況は開催日ごと、通知ジョブは予定ごとに記録します。通知ジョブの状態は `pending`（待機中）、`sent`（送信済み）、`failed`（失敗）です。

掲載時に `register_google_calendar` が `true`（既定）の場合、時刻未定の終日予定を含む全開催日を `calendar_event_syncs` に一括で予約します。`false` の場合は予約を作らず、活動詳細には `google_calendar: null` を返します。すべての開催日が `registered` になると、最初の開催日へのリンクを返します。失敗が確定した日があれば `failed`、それ以外は `pending` です。

Cron は `next_attempt_at` を迎えた予約を取得し、送信中は次の取得時刻を2分後に設定します。結果は取得時の `attempt_count` と一致する場合だけ保存します。中断時と再試行時には開催日 ID と同じ `google_event_id` で Google 側の登録状況を照合します。[4回目のマイグレーション](../migrations/0004_calendar_sync.sql)ではエラーの記録欄と索引を追加し、既存の行は変更しません。旧版で作成された `next_attempt_at` が NULL の予約は自動送信しません。

受付開始と予定掲載の POST には `Idempotency-Key` を指定できます。運営メンバー、操作、キーの組でリクエストのハッシュと最初の成功時の応答を保存する設計です。同じキーと内容の再送には保存した応答を返し、内容が異なる場合は `409` と `idempotency_key_reused` を返します。

### 予定の削除

`DELETE /api/organizer/activities/{activity_id}` は、日程調整の権限がある運営メンバーが掲載済みの予定を物理削除する API です。外部キーの参照元から順に、`calendar_event_syncs`、`activity_occurrences`、`activity_notification_jobs`、`activities` の行を1つのバッチで削除します。対面活動を削除すると `(cycle_id, candidate_id)` の組が空くため、候補日は `GET /api/organizer/activity-candidates` で `unregistered` に戻り、もう一度掲載できます。存在しない ID と削除済みの ID には `404` を返します。`activities` の DELETE が削除した行数で判定するため、同じ予定への削除が重なっても `204` を返すのは1件だけです。

同じバッチで、`discord_notifications` のうち ID が `activity:{activity_id}:day_of:` で始まり、状態が `pending` か `failed` の当日案内と、その `activity_attendance_polls` を削除します。送信済み（`sent`）の投稿と、送信中（`sending`）の通知、それらの出欠は残します。削除後は月間一覧に予定が含まれないため、Cron は当日案内を予約しません。Cron が削除前に一覧を取得していた場合に備え、当日案内の予約は予定が残っているかの確認と同じ INSERT 文で行い、出欠は予約済みの当日案内がある場合だけ登録します。掲載時の `api_idempotency_keys` は残すため、同じキーで掲載を再送しても予定は作り直されません。

## テーブル一覧

| テーブル | 保存する内容 |
| --- | --- |
| `organizers` | 運営メンバーのメールアドレスと日程調整の権限 |
| `scheduling_cycles` | 対象月、タイトル、回答締切、自動調整期限、調整の状態 |
| `scheduling_candidates` | 調整回で提示した日付、開始・終了時刻、会場 |
| `scheduling_cycle_members` | 調整回ごとの回答対象者 |
| `scheduling_responses` | 調整回ごとの回答者と回答日時 |
| `scheduling_response_choices` | 回答者が参加できると答えた候補日 |
| `scheduling_candidate_results` | 掲載できる候補日と集計時点の参加可能人数 |
| `activities` | 掲載済みの対面活動・イベントと案内、対面活動の掲載元 |
| `activity_occurrences` | 予定ごとの開催日と開始・終了時刻 |
| `calendar_notes` | 月間一覧に表示する日付ごとの注記 |
| `school_events` | 学年暦から取り込む学校関係の予定（祝日授業日など）。日付・種類・取り込み元の組で1件 |
| `api_idempotency_keys` | 再送キー、リクエストのハッシュ、成功時の HTTP ステータスと応答本文 |
| `calendar_event_syncs` | 開催日ごとの共有カレンダーの予定 ID、登録状況、再試行情報 |
| `activity_notification_jobs` | 予定ごとの通知状況と再試行情報 |
| `discord_notifications` | Discord への投稿予約、送信状態、メッセージ ID、再試行情報 |
| `activity_attendance_polls` | 当日案内の開催日、出欠リアクションの付与状況、最後に表示した出欠の件数 |

## Discord 通知

対面活動と日程調整の通知は `discord_notifications` に1件ずつ予約します。`id` は呼び出し側が決める通知の識別子（例 `activity:{activity_id}:published`）で、同じ ID の予約は1件だけ保存されます。投稿先の `channel_id` は予約時に保存し、指定がなければ Worker の設定 `DISCORD_CHANNEL_ID` を使います。状態は `pending`（送信待ち・再試行待ち）、`sending`（送信中）、`sent`（送信済み）、`failed`（失敗）です。

毎分の Cron は `next_attempt_at` を過ぎた通知を条件付き UPDATE で1件ずつ確保し、`sending` にして2分間の処理期限とトークンを設定します。Cron が重複して動いても、同じ通知を確保できるのは1つの実行だけです。投稿には通知 ID から作った `nonce` と `enforce_nonce` を付けるため、数分以内の再送では Discord が既存のメッセージを返します。

タイムアウト、通信エラー、`5xx`、処理期限切れなど、投稿されたかどうか分からない失敗が起きると、その送信の開始時刻を `uncertain_since` に保存します。投稿する本文の最終行には、通知 ID から作った識別子を `-# 通知 xxxxxxxxxxxx`（Discord の小さな補足テキスト）として加えています。以後の再試行では、投稿する前に `uncertain_since` の1分前以降に Bot が投稿したメッセージを取得し、最終行の識別子が一致するものを探します。見つかればそのメッセージ ID を保存して `sent` にするので、nonce の有効期間を過ぎた再試行でも二重に投稿しません。Discord がリンクプレビューで埋め込みを追加しても本文は変わらず、同じ本文の別の通知とも区別できます。照合に失敗した場合は投稿せずに再試行します。

日程調整の受付開始の通知（`scheduling:{cycle_id}:opened`）は、調整回の登録と同じ一括処理で予約します。毎分の Cron は送信処理の前に、調整回が `collecting` かつ回答締切前でないこの通知を投稿せずに `failed` とします（`last_error` は「送信対象外のため投稿しませんでした」で始まります）。

送信に成功すると `sent` にしてメッセージ ID と送信日時を保存します。一時的な失敗（上記の結果不明の失敗と `429`）は1・2・4・8・16分後に再試行し、6回目でも失敗したら `failed` にします。トークンや権限、チャンネル ID の誤りなど `4xx` の応答はすぐに `failed` にします。`failed` の通知は `retry_failed_notification` で再び送信対象にできます。

### 当日案内の出欠

対面活動の当日案内を予約すると、`activity_attendance_polls` に通知 ID と開催日（日本時間）を1行登録します。案内が `sent` になると、毎分の Cron が保存済みのメッセージ ID の投稿に「✅ 参加」「❌ 不参加」のリアクションを付け、`reactions_added_at` を保存します。リアクションの付与は繰り返しても結果が同じなので、付与だけ失敗した場合は投稿し直さず、同じ投稿に1・2・4・8分後、その後は15分ごとに付け直します。権限不足（`403`）など `4xx` の応答でも諦めず、権限を直した後の実行で付けられるようにします。失敗の理由は `last_error` に残します。開催日を過ぎた案内には付けません。

出欠の機能を入れる前に予約・投稿した当日案内（日本時間11時以降にマイグレーションを適用した場合など）も、毎分の Cron がその日の `activity:*:day_of:{当日}` の通知を `activity_attendance_polls` に登録し、保存済みのメッセージ ID の投稿にリアクションを付けて集計します。この案内には、件数と一緒に出欠の案内の行も書き加えます。書き加えると Discord の本文の上限（2,000文字）を超える場合は、活動名の末尾だけを「…」で省略し、開催時刻・会場・案内・件数・識別子の行は残します。

開催日の間は5分ごとに投稿を取得し、絵文字ごとの件数から Bot 自身の分を除いて数えます。同じ人が両方を押すと、参加と不参加にそれぞれ1件を計上します。件数が `attending_count`・`absent_count` と変わったときだけ、本文の識別子の行の前に `出欠: 参加 N件 / 不参加 M件` を加えて投稿を書き換えます。リアクションの取り消しも次の集計で反映されます。取得や編集に失敗した場合は前回の件数を残し、次の集計で再び取得します。

対面活動の当日案内は、通知 ID を `activity:{activity_id}:day_of:{YYYY-MM-DD}`、送信日時をその日の日本時間10時として予約します。毎分の Cron が10時から1時間の間だけ月間一覧と同じ取得処理（`store.list_month_activities`）で当日の予定を取得し、`kind = 'activity'` かつ `status = 'confirmed'` の予定を対象にします。同じ ID の予約は1件だけなので、10時の実行が失敗しても後の実行で予約でき、二重に投稿しません。当日の予定がイベントだけ、または予定がない日は予約しません。出欠の件数（最大5桁）と識別子の行を加えても上限の2,000文字に収まるよう、長い活動名は予約時に末尾を「…」で省略します。

## ER図

図中の `PK` は主キー、`FK` は外部キー、`UK` は一意キーを表します。複数の列に `PK` が付いている場合は、その列の組が主キーです。`calendar_notes` と `school_events` は日付単位の注記を保存する独立したテーブルです。

```mermaid
erDiagram
    direction TB

    organizers {
        TEXT id PK
        TEXT email UK
        INTEGER access_scheduling
    }

    schedulingCycles["scheduling_cycles"] {
        TEXT id PK
        TEXT target_month UK
        TEXT title
        TEXT status
        TEXT answer_deadline_at
        TEXT decision_deadline_at
    }

    schedulingCandidates["scheduling_candidates"] {
        TEXT cycle_id PK, FK
        TEXT id PK
        TEXT local_date "UNIQUE (cycle_id, local_date)"
        TEXT starts_at
        TEXT ends_at
        TEXT location_json "NULL 可"
    }

    schedulingCycleMembers["scheduling_cycle_members"] {
        TEXT cycle_id PK, FK
        TEXT organizer_id PK, FK
    }

    schedulingResponses["scheduling_responses"] {
        TEXT cycle_id PK, FK
        TEXT organizer_id PK, FK
        TEXT submitted_at
    }

    schedulingResponseChoices["scheduling_response_choices"] {
        TEXT cycle_id PK, FK
        TEXT organizer_id PK, FK
        TEXT candidate_id PK, FK
    }

    schedulingCandidateResults["scheduling_candidate_results"] {
        TEXT cycle_id PK, FK
        TEXT candidate_id PK, FK
        INTEGER available_count
    }

    activities {
        TEXT id PK
        TEXT kind
        TEXT title
        TEXT status
        TEXT description "NULL 可"
        TEXT participant_note "NULL 可"
        TEXT location_json "NULL 可"
        TEXT official_event_url "NULL 可"
        TEXT cycle_id FK "NULL 可"
        TEXT candidate_id FK "NULL 可・UNIQUE (cycle_id, candidate_id)"
    }

    activityOccurrences["activity_occurrences"] {
        TEXT id PK
        TEXT activity_id FK
        TEXT local_date
        TEXT starts_at "NULL 可"
        TEXT ends_at "NULL 可"
    }

    calendarNotes["calendar_notes"] {
        TEXT local_date PK
        TEXT label PK
    }

    schoolEvents["school_events"] {
        TEXT local_date PK
        TEXT event_type PK
        TEXT source PK
        TEXT title
        TEXT description
        INTEGER academic_year
        TEXT source_url
        TEXT created_at
        TEXT updated_at
    }

    apiIdempotencyKeys["api_idempotency_keys"] {
        TEXT organizer_id PK, FK
        TEXT operation PK
        TEXT key PK
        TEXT request_hash
        INTEGER response_status
        TEXT response_json
    }

    calendarEventSyncs["calendar_event_syncs"] {
        TEXT occurrence_id PK, FK
        TEXT status
        TEXT google_event_id UK
        TEXT event_url "NULL 可"
        INTEGER attempt_count
        TEXT next_attempt_at "NULL 可"
        TEXT last_error "NULL 可"
    }

    activityNotificationJobs["activity_notification_jobs"] {
        TEXT activity_id PK, FK
        TEXT status
        INTEGER attempt_count
        TEXT next_attempt_at "NULL 可"
    }

    organizers ||--o{ schedulingCycleMembers : "回答対象になる"
    organizers ||--o{ apiIdempotencyKeys : "再送キーを使う"
    schedulingCycles ||--|{ schedulingCandidates : "候補日を持つ"
    schedulingCycles ||--o{ schedulingCycleMembers : "回答対象者を持つ"
    schedulingCycleMembers ||--o| schedulingResponses : "回答する"
    schedulingResponses ||--o{ schedulingResponseChoices : "参加可能日を持つ"
    schedulingCandidates ||--o{ schedulingResponseChoices : "回答で選択される"
    schedulingCandidates ||--o| schedulingCandidateResults : "掲載候補になる"
    schedulingCandidateResults |o..o| activities : "掲載元になる"
    activities ||..|{ activityOccurrences : "開催日を持つ"
    activities ||--o| activityNotificationJobs : "通知ジョブを持つ"
    activityOccurrences ||--o| calendarEventSyncs : "共有カレンダーと連携する"
```

## 初回マイグレーション

初回マイグレーションで13テーブルを作成します。2回目のマイグレーションで `discord_notifications` を、3回目で `activity_attendance_polls` を追加します。各テーブルは `STRICT` とし、必須列に `NOT NULL` を指定しています。日時は固定桁の UTC 文字列、開催日や候補日は日本時間の `YYYY-MM-DD` として扱う設計です。 [マイグレーション SQL](../migrations/0001_initial.sql)

| インデックスの対象 | 用途 |
| --- | --- |
| `activity_occurrences(local_date, activity_id)` | 開催日の範囲で月間一覧を検索 |
| `activity_occurrences(activity_id, local_date)` | 活動詳細で予定ごとの開催日を取得 |
| `scheduling_response_choices(cycle_id, candidate_id)` | 調整回の候補日ごとに参加可能人数を集計 |
| `calendar_event_syncs(status, next_attempt_at, occurrence_id)` | 共有カレンダーへの登録時刻を迎えた開催日を取得 |

ローカル D1 に適用する場合は `backend/` で次のコマンドを実行します。開発環境の準備はルートの README に記載しています。 [README](../../README.md)

```sh
uv run --locked pywrangler d1 migrations apply circle-battle-team-a-db --local
```

## 仕様案で未確定の項目

- 候補日を掲載対象とする参加可能人数の条件と、締切時点の未回答者の扱い。
