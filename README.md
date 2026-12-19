# 対面活動自動化 bot

運営メンバー間の対面活動の日程調整と通知を自動化するためのモノレポです。React Router のビルド成果物を Workers Static Assets で配信し、FastAPI を Python Workers 上で動かします。データベースは Cloudflare D1 です。

## 開発に必要なもの

- Node.js 22.12 以上と npm
- Python 3.13 以上と uv 0.13.4 以上

## ローカル Worker の起動

リポジトリのルートから実行します。Worker が `frontend/build/client` を配信するため、フロントエンドを更新したときは再ビルドします。

```sh
(cd frontend && npm ci && npm run build)
cd backend
uv sync --locked
uv run --locked pywrangler d1 migrations apply DB --local
uv run --locked pywrangler dev --local
```

ローカル D1 は Wrangler が用意します。`backend/wrangler.jsonc` のトップレベルはローカル用の仮 ID、本番用の D1 は `env.production` に設定しています。 [D1 のローカル開発](https://developers.cloudflare.com/d1/best-practices/local-development/)

## 起動と D1 接続の確認

| URL | 確認内容 |
| --- | --- |
| `http://127.0.0.1:8787/` | 「対面活動自動化 bot」の初期画面が表示される |
| `http://127.0.0.1:8787/docs` | Swagger UI で API の仕様案を確認し、実装済みの API を試せる |
| `http://127.0.0.1:8787/openapi.json` | OpenAPI 仕様を取得できる |
| `http://127.0.0.1:8787/health` | API が `{"status":"ok"}` を返す |
| `http://127.0.0.1:8787/health/db` | Worker が D1 に `SELECT 1` を実行し、`{"status":"ok"}` を返す |

Swagger UI の「仕様案」には、将来の API の入力項目・レスポンス例・認証条件を掲載しています。ローカルで仕様案のパスを呼び出すと `404` が返ります。

ブラウザーの開発者ツールの **Application** タブで、**Manifest** にアプリ名が表示され、**Service Workers** で `/sw.js` が有効になっていることを確認します。

ローカル D1 に直接問い合わせるには、別のターミナルで `backend/` から実行します。

```sh
uv run --locked pywrangler d1 execute circle-battle-team-a-db --local --command "SELECT 1 AS healthy;"
```

フロントエンド単体で開発するときは `frontend/` で `npm run dev` を使えます。型チェックとビルドは `npm run typecheck` と `npm run build` で実行します。

## Cloudflare Access と本人確認

活動一覧と詳細は公開し、日程登録と日程調整は運営メンバーに限定します。公開画面から運営画面を選ぶと、`GET /api/me` で権限を確認します。未認証の場合は `/login` から保護されたページをブラウザーで開きます。直接リンクの場合は先に Access が認証を求めます。確認コードの送信・再送・照合は Cloudflare が行い、認証後は指定した月、タブ、調整回に戻ります。

日程登録・日程調整の右上にある「ログアウト」から、確認後に [Cloudflare Access のログアウト](https://developers.cloudflare.com/cloudflare-one/access-controls/access-settings/session-management/#log-out-as-a-user) を実行します。権限不足の画面からも同じ操作ができます。未保存の入力内容は失われ、同じ Access チームの他のアプリからもログアウトします。発行済みのトークンが無効になるまでに 20〜30 秒かかることがあります。

ログアウト後は公開の活動一覧に戻ります。操作したタブの `sessionStorage` に確認待ちの印だけを残し、一覧で一度だけ `GET /api/me` を呼んで未認証になったことを確認します。ストレージが使えない場合もログアウトを実行しますが、完了通知は表示しません。

### Access の設定

1. Cloudflare Zero Trust の ID プロバイダーに [One-time PIN](https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/) を追加します。
2. [セルフホスト型のアプリケーション](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) を1つ作り、同じホストの `/register`、`/adjust`、`/api/me`、`/api/organizer`、`/api/scheduling` を保護します。配下のパスも対象です。Cookie Path Attribute はオフにして、画面と API で同じ認証を使います。`/login`、`/check`、`/activities/*`、`/api/activities` とその配下、静的ファイルは公開します。
3. ログイン方法は One-time PIN のみにします。[Allow ポリシー](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/) の Include には Emails で個別の許可アドレスを指定します。Everyone やログイン方法だけを Include にすると対象が広がります。

Worker の環境変数に次の2つを設定します。ローカルでは `backend/.dev.vars` を使います。

- `CF_ACCESS_ISSUER` はチームの発行者 URL（例 `https://team.cloudflareaccess.com`、末尾のスラッシュなし）
- `CF_ACCESS_AUD` は対象の Access アプリケーションの Audience タグ

### 運営メンバーの登録・停止

Access の許可リストと D1 の両方を設定します。次の SQL はサンプルです。対象のデータベースを確認し、メールアドレスを Access が返す値に置き換えて実行します。実際のアドレスはリポジトリに保存しません。

```sql
-- 登録または再開。登録済みの場合は既存の ID と回答履歴を維持する。
INSERT INTO organizers (id, email, access_scheduling)
VALUES (lower(hex(randomblob(16))), 'organizer@example.com', 1)
ON CONFLICT(email) DO UPDATE SET access_scheduling = 1;
```

停止時は D1 で対象者の `access_scheduling` を `0` に更新し、Access の許可リストからも外します。D1 の判定は運営 API の呼び出しごとに行うので、発行済みの JWT が有効な間も権限の変更が反映されます。

### 認証の確認

ローカルのフロントエンドから実際のメール認証を試す場合は、次のコマンドで開発サーバーを起動します。

```sh
cd frontend
VITE_ACCESS_ORIGIN=https://circle-battle-team-a.peach-tech.dev npm run dev -- --host 127.0.0.1 --port 5173
```

[ローカルの日程登録](http://127.0.0.1:5173/register) を開き、「Cloudflare Access でログイン」を選択します。認証後は [本番の日程登録](https://circle-battle-team-a.peach-tech.dev/register) に移動します。Cookie は本番ホストでのみ扱います。ここから登録や回答を行うと本番の D1 が更新されます。`VITE_ACCESS_ORIGIN` は開発サーバーでのみ使用します。

Access アプリケーションを作り直した場合は、`backend/wrangler.jsonc` の `env.production.vars` で発行者と Audience タグを更新し、[本番への自動デプロイ](#本番への自動デプロイ)で反映します。

ブラウザーの認証は `CF_Authorization` Cookie を使います。Worker は Access が付けた `Cf-Access-Jwt-Assertion` を受け取り、設定した発行者の `/cdn-cgi/access/certs` の公開鍵で RS256 署名を検証します。発行者、対象アプリ、有効期限、メールアドレスも確認します。ローカルで Access を経由せずに `GET /api/me` を呼ぶと、Cookie やメールのヘッダーがあっても `401` になります。

検証済みのメールアドレスが D1 の `organizers.email` に一致しなければ `403`、登録済みなら `200` で `email` と `permissions.access_scheduling` を返します。権限が `false` の場合も本人情報を取得できます。

ほかの運営向け API では、ルートの引数を `organizer: Organizer = Depends(require_scheduling_organizer)` とします（`from auth import Organizer, require_scheduling_organizer`）。日程調整の権限がなければ `403` になります。認可後は `organizer.id`（D1 の文字列 ID）と `organizer.email` を参照できます。OpenAPI には `openapi_extra={"security": [{"CloudflareAccess": []}]}` と、`401`・`403` の `ApiError` を指定します。

認証のテストでは、JWT を Node.js の Web Crypto で生成した一時鍵で署名します。実際の Access との通信はテストの対象外です。

## CI での検証

`main` 宛ての PR と `main` への push では、フロントエンドの型チェックとビルド、バックエンドの pytest を実行し、ローカル Worker と D1 を使って API、OpenAPI、マイグレーション、Swagger UI、PWA、公開後の疎通確認スクリプトを検証します。手元で同じテストを実行する手順です。

```sh
(cd frontend && npm ci && npm run typecheck && npm run build && npx playwright install chromium)
(cd backend && npm install --no-save --package-lock=false wrangler@4.172.1)
(cd backend && uv sync --locked && uv run --locked pytest)
(cd backend && uv run --locked python scripts/check_d1_migrations.py origin/main)
(cd frontend && npm run test:integration)
```

マイグレーションテストは毎回空のローカル D1 を作ります。比較先にマイグレーションがある場合は、そのスキーマにデータを保存してから更新し、データが残ることも検証します。Playwright は空のローカル D1 にマイグレーションと `backend/tests/seed.sql` を適用し、`127.0.0.1:8788` でテスト用の Worker を起動します。

## 本番への自動デプロイ

PR のマージを含む `main` への push で、[CI](.github/workflows/ci.yml) のテストがすべて通ると `Deploy to Cloudflare` が始まります。PR の検証や他のブランチへの push では本番を変更しません。

### 初期設定

1. Cloudflare で既存の Worker `circle-battle-team-a`、カスタムドメイン `circle-battle-team-a.peach-tech.dev`、D1 `circle-battle-team-a-db` が [本番設定](backend/wrangler.jsonc) の `env.production` と一致することを確認します。Access のポリシーは上記の手順で設定します。
2. 対象アカウントでデプロイ専用の API トークンを作成します。[対象 Worker の Editor](https://developers.cloudflare.com/workers/authorization/workers/) と、マイグレーション用の [D1 の編集権限](https://developers.cloudflare.com/d1/best-practices/import-export-data/)（Account → D1 → Edit）を付与します。既存ドメインの紐付けを変えない運用では、DNS や Access の編集権限は不要です。
3. GitHub の **Settings → Environments** で [環境](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) `production` を作ります。**Deployment branches and tags** で **Selected branches and tags** を選び、許可する Branch に `main` だけを追加します。
4. その環境の **Environment secrets** に `CLOUDFLARE_ACCOUNT_ID`（アカウント ID）と `CLOUDFLARE_API_TOKEN`（手順 2 のトークン）を登録します。値はリポジトリに書かず、ログにも出力しません。ワークフローでは D1 更新と Worker 公開のステップだけに渡します。

### 公開の流れ

1. テストに使った `frontend/build/client` を同じ実行の成果物から取得し、同じコミットの Python API と一緒に Wrangler の dry run で確認します。
2. [本番ジョブを直列に実行](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)し、D1 更新の直前に対象コミットが `main` の先頭かを確認します。古い実行は本番を変更せずに終了します。移行中に次の push があっても、進行中の処理は中断しません。
3. `backend/` で `uv run --locked pywrangler d1 migrations apply DB --env production --remote` を実行します。[未適用の SQL だけ](https://developers.cloudflare.com/workers/wrangler/commands/d1/#d1-migrations-apply)が対象で、未適用分がなければそのまま公開に進みます。失敗すると公開は止まります。
4. `uv run --locked pywrangler deploy --env production --keep-vars` で API と静的ファイルを同時に公開します。Access の発行者と Audience、D1 の接続先、毎分の Cron は Wrangler 設定を使い、Cloudflare 上で追加した変数も維持します。
5. [活動一覧](https://circle-battle-team-a.peach-tech.dev/check) がテスト済みの JavaScript を参照する HTML を返すことと、[D1 のヘルスチェック](https://circle-battle-team-a.peach-tech.dev/health/db) が `{"status":"ok"}` を返すことを個別に確認します。どちらも HTTP 200 が必要です。

### 失敗時の再実行

GitHub の **Actions → CI** で最新の `main` の実行を開き、失敗したステップを確認します。

- 一時的な通信障害や Secrets の設定ミスは、原因を解消してから [Re-run failed jobs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs) を選びます。ビルド成果物が期限切れなら **Re-run all jobs** を選びます。
- D1 の移行途中で失敗しても、成功済みの SQL は残ります。再実行では適用済みのファイルを飛ばします。コードや SQL を修正する場合は `main` に反映し、新しい実行を確認します。適用済みの SQL は変更せず、新しいファイルを追加します。
- `Check /check` または `Check /health/db` で失敗した時点では、すでに公開済みです。該当 URL と Worker のログを確認してください。自動ロールバックはありません。D1 の変更は公開前に適用されるため、直前の API でも動く形で追加します。

## 共有 Google カレンダーへの自動登録

対面活動とイベントの登録画面では「Googleカレンダーに登録する」が最初からオンになっています。チェックを外すとアプリへの掲載と通知だけを行います。API からは `POST /api/organizer/activities` に `register_google_calendar: false` を指定します。省略時は `true` です。

アプリへの掲載時に D1 に登録を予約し、毎分の Cron が開催日ごとに予定を作成します。開始・終了時刻は日本時間です。時刻がない日は終日予定とし、Google の終了日には翌日を指定します。予定にはタイトル、会場と該当日の活動詳細リンクを載せます。日程調整中の候補日と個人のカレンダーは対象外です。掲載後の変更や取り消しは Google 側にも手動で反映してください。

### Google と Cloudflare の設定

1. Google Cloud で Google Calendar API を有効にし、このアプリ専用の[サービスアカウント](https://developers.google.com/identity/protocols/oauth2/service-account)を作ります。運営メンバーが所有する共有カレンダーの設定で、このアカウントのメールアドレスに「予定の変更」権限を付けます。メンバーには別途[閲覧権限](https://developers.google.com/workspace/calendar/api/concepts/sharing)を付けます。個人ごとの Google 認証やドメイン全体の委任は不要です。
2. カレンダーの設定の「カレンダーの統合」からカレンダー ID を控え、サービスアカウントの JSON 鍵を安全な場所に保存します。鍵をリポジトリやフロントエンドに置かないでください。
3. `backend/` から以下のコマンドを実行し、それぞれの値を入力します。`GOOGLE_SERVICE_ACCOUNT_JSON` には鍵の JSON 全体を渡します。ファイルから渡す場合は標準入力を使えます。活動詳細リンクの起点には既存の `APP_ORIGIN` を使います。

```sh
uv run --locked pywrangler secret put GOOGLE_CALENDAR_ID --env production
uv run --locked pywrangler secret put GOOGLE_SERVICE_ACCOUNT_JSON --env production < /path/to/service-account.json
uv run --locked pywrangler secret put GOOGLE_CALENDAR_ALERT_CHANNEL_ID --env production
```

`GOOGLE_CALENDAR_ALERT_CHANNEL_ID` は登録失敗を知らせる運営専用の Discord チャンネル ID です。通知には後述の `DISCORD_BOT_TOKEN` とチャンネルへの投稿権限が必要です。通常の案内先には自動で転送しません。Discord の設定にかかわらずカレンダー登録は動作し、失敗が確定すると Workers のログにも開催日 ID と理由を記録します。

### 登録結果の確認と再試行

- ローカルでは `backend/.dev.vars` にテスト専用のカレンダー ID、鍵の JSON（1行の文字列）、`APP_ORIGIN` を設定します。テスト用のカレンダーでも実際に予定が作られます。各設定を省いた状態で実行する自動テストでは Google への通信は行いません。
- `uv run --locked pywrangler dev --local --test-scheduled` で起動し、テスト用 D1 に登録待ちのデータがある状態で `/cdn-cgi/handler/scheduled` を開くと定期処理を試せます。カレンダー ID、鍵、`APP_ORIGIN` のどれかが未設定の間は登録待ちのままです。設定を揃えると送信を開始します。連携機能の導入前の予約（`next_attempt_at` が NULL の `pending`）は自動送信しません。
- `GET /api/activities/{activity_id}` の `google_calendar` は対象外なら `null`、登録待ちなら `status: pending` です。すべての開催日で成功すると `registered` になり、活動詳細の「共有 Google カレンダー」から最初の開催日の予定を開けます。1件でも失敗が確定した場合は `failed` です。
- 通信障害や利用制限の場合は1、2、4、8、16分後を目安に再試行します。再送前には同じ[予定 ID で照合](https://developers.google.com/workspace/calendar/api/guides/create-events)します。権限不足や再試行の上限に達した場合は、D1 で以下の SQL を使って失敗した日を確認し、設定を修正してください。

```sql
SELECT o.activity_id, o.local_date, s.occurrence_id, s.attempt_count, s.last_error
FROM calendar_event_syncs s JOIN activity_occurrences o ON o.id = s.occurrence_id
WHERE s.status = 'failed';

-- 修正後に対象の開催日 ID を指定して再度照合する。登録済みの予定には触れない。
UPDATE calendar_event_syncs
SET status = 'pending', next_attempt_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
WHERE occurrence_id = '対象の開催日 ID' AND status = 'failed';
```

## 学年暦の取り込み

成蹊大学の学年暦 PDF（https://www.seikei.ac.jp/university/pdf/koyomi.pdf）から「祝日授業日」を抜き出し、D1 の `school_events` に学校関係の予定として登録します。月間一覧では「学校関係」の注記として表示されます。年度の学年暦が公開されたら、`backend/` で次の順に実行します。

```sh
# 差分の確認だけ（DB は書き換えない）
uv run --script scripts/import_school_calendar.py --target production --dry-run
# 本番の D1 に登録
uv run --script scripts/import_school_calendar.py --target production
```

ローカルの D1 に試すときは `--target local` を指定します（必要なら `--persist-to` で Wrangler の状態ディレクトリを指定）。手元の PDF を読むには `--pdf <ファイル>` を使います。本番への書き込みには、デプロイと同じく Wrangler で Cloudflare にログインしているか、`CLOUDFLARE_API_TOKEN` と `CLOUDFLARE_ACCOUNT_ID` が必要です。

- 年度は PDF の表題（「2026年度 学年暦」）から決め、1〜3月の日付は翌年として扱います。
- PDF の取得失敗、年度不明、抽出0件、曜日の不一致、記載数と抽出件数の不一致のときは書き込まずに終了コード 1 で終わります。
- 再実行しても重複せず、内容が変わった行だけを更新します。PDF から消えた日付は削除せず「削除候補」として表示します。ほかの年度や、取り込み元が違う手入力の行、`calendar_notes` の注記は変更しません。

## Cron Triggers と Web Push の設定

- **Cron Triggers** は `backend/wrangler.jsonc` の `triggers.crons` で毎分実行します。日程調整ジョブは同じスケジュール処理（`backend/src/scheduled.py`）から呼び出し、締切は日本時間（`Asia/Tokyo`）で判定します。 [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)

- **対面活動の自動受付** は日本時間の毎月10日09:05から19日23:59:59まで、翌月の調整回が未作成なら開始を試みます。`backend/wrangler.jsonc` のローカル用 `vars.SCHEDULING_EXCLUDED_DATES` または本番用 `env.production.vars.SCHEDULING_EXCLUDED_DATES` に、祝日や休館日を `"2027-01-01,2027-01-11"` のように日本時間の日付で指定します。空文字は除外日の指定なしです。設定が不正な場合は自動受付を見送り、ログに理由を記録します。開始済みの調整回には、設定変更後も受付開始時の候補日時と回答対象者が残ります。

- **Discord 通知** は Cron が送信予定時刻を迎えた通知を投稿します。Bot トークンは Worker Secret `DISCORD_BOT_TOKEN`（`uv run --locked pywrangler secret put DISCORD_BOT_TOKEN`）に、既定の投稿先のチャンネル ID は `DISCORD_CHANNEL_ID` に設定します。ローカルでは `backend/.dev.vars` を使い、トークンが未設定なら送信しません。Bot には投稿先チャンネルの「チャンネルを見る」「メッセージを送信」「メッセージ履歴を読む」の権限が必要です（履歴は、タイムアウト後に投稿済みかどうかを照合するために読みます）。照合のため、投稿の最終行に通知の識別子（`-# 通知 xxxxxxxxxxxx`）が小さく表示されます。

  通知は `services.discord_notifications.enqueue_notification(env, 通知ID, 本文, 送信日時)` で予約します。`channel_id` を省略すると、予約した時点の `DISCORD_CHANNEL_ID` を投稿先として保存します。別のチャンネルに送る場合は `channel_id` を渡します。送信状態と Discord のメッセージ ID は D1 の `discord_notifications` に保存します。ローカルで定期処理を試すには `pywrangler dev --local --test-scheduled` で起動し、`/cdn-cgi/handler/scheduled` を開きます。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/)

  対面活動の当日案内は、日本時間10時から1時間の間の Cron が当日開催の確定済みの対面活動を調べ、活動・開催日ごとに1件予約します（`services/activity_day_notifications.py`）。投稿先は `DISCORD_CHANNEL_ID` です。投稿後に Bot が「✅ 参加」「❌ 不参加」のリアクションを付け、開催日の間は5分ごとに Bot 自身の分を除いた件数を同じ投稿に書き込みます（`services/activity_attendance.py`）。このため Bot には「リアクションの追加」の権限も必要です。

  日程調整の受付開始は、調整回の登録と同じ一括処理で通知を1件予約します（`services/scheduling_open_notifications.py`）。日本時間12時までに開始した回は当日12時、12時を過ぎて開始した回は翌日12時に、回答画面のリンク（`{APP_ORIGIN}/adjust?cycle={調整回ID}`）と回答締切を投稿します。毎分の Cron は送信処理の前に、受付中かつ締切前でない回の通知を投稿せずに `failed`（`last_error` に「送信対象外」）とします。リンクの起点は `APP_ORIGIN`（本番は `wrangler.jsonc` の `env.production.vars`、ローカルは `backend/.dev.vars`）に設定し、`APP_ORIGIN` か `DISCORD_CHANNEL_ID` が未設定なら予約せずに受付だけを開始します。

- **Web Push** は `backend/.dev.vars.example` に VAPID の公開鍵・秘密鍵・連絡先の変数名を用意しています。通知送信を実装する段階で、送信用 TypeScript Worker と Service Binding を設定し、VAPID 秘密鍵は送信側の Worker Secret に登録します。スマートフォンでの検証は HTTPS で行い、iPhone ではホーム画面に追加したアプリを起動します。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) · [iPhone の Web Push](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)
