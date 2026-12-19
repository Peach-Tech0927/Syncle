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

本番への再デプロイは、リポジトリのルートで `(cd frontend && npm run build)`、続いて `(cd backend && uv run --locked pywrangler deploy --env production --keep-vars)` を実行します。Access アプリケーションを作り直した場合は、先に `env.production.vars` の発行者と Audience タグを更新します。

ブラウザーの認証は `CF_Authorization` Cookie を使います。Worker は Access が付けた `Cf-Access-Jwt-Assertion` を受け取り、設定した発行者の `/cdn-cgi/access/certs` の公開鍵で RS256 署名を検証します。発行者、対象アプリ、有効期限、メールアドレスも確認します。ローカルで Access を経由せずに `GET /api/me` を呼ぶと、Cookie やメールのヘッダーがあっても `401` になります。

検証済みのメールアドレスが D1 の `organizers.email` に一致しなければ `403`、登録済みなら `200` で `email` と `permissions.access_scheduling` を返します。権限が `false` の場合も本人情報を取得できます。

ほかの運営向け API では、ルートの引数を `organizer: Organizer = Depends(require_scheduling_organizer)` とします（`from auth import Organizer, require_scheduling_organizer`）。日程調整の権限がなければ `403` になります。認可後は `organizer.id`（D1 の文字列 ID）と `organizer.email` を参照できます。OpenAPI には `openapi_extra={"security": [{"CloudflareAccess": []}]}` と、`401`・`403` の `ApiError` を指定します。

認証のテストでは、JWT を Node.js の Web Crypto で生成した一時鍵で署名します。実際の Access との通信はテストの対象外です。

## マージ前の CI

`main` 宛ての PR では、フロントエンドの型チェックとビルド、バックエンドの pytest を実行し、ローカル Worker と D1 を使って API、OpenAPI、マイグレーション、Swagger UI、PWA を確認します。手元で同じテストを実行する手順です。

```sh
(cd frontend && npm ci && npm run typecheck && npm run build && npx playwright install chromium)
(cd backend && uv sync --locked && uv run --locked pytest)
(cd backend && uv run --locked python scripts/check_d1_migrations.py origin/main)
(cd frontend && npm run test:integration)
```

マイグレーションテストは毎回空のローカル D1 を作ります。比較先にマイグレーションがある場合は、そのスキーマにデータを保存してから更新し、データが残ることも検証します。Playwright は空のローカル D1 にマイグレーションと `backend/tests/seed.sql` を適用し、`127.0.0.1:8788` でテスト用の Worker を起動します。

## Cron Triggers と Web Push の設定

- **Cron Triggers** は `backend/wrangler.jsonc` の `triggers.crons` で毎分実行します。日程調整ジョブを追加するときも同じスケジュール処理（`backend/src/scheduled.py`）から呼び出します。日程調整の締切は日本時間（`Asia/Tokyo`）で判定します。 [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)

- **Discord 通知** は Cron が送信予定時刻を迎えた通知を投稿します。Bot トークンは Worker Secret `DISCORD_BOT_TOKEN`（`uv run --locked pywrangler secret put DISCORD_BOT_TOKEN`）に、既定の投稿先のチャンネル ID は `DISCORD_CHANNEL_ID` に設定します。ローカルでは `backend/.dev.vars` を使い、トークンが未設定なら送信しません。Bot には投稿先チャンネルの「チャンネルを見る」「メッセージを送信」「メッセージ履歴を読む」の権限が必要です（履歴は、タイムアウト後に投稿済みかどうかを照合するために読みます）。照合のため、投稿の最終行に通知の識別子（`-# 通知 xxxxxxxxxxxx`）が小さく表示されます。

  通知は `services.discord_notifications.enqueue_notification(env, 通知ID, 本文, 送信日時)` で予約します。`channel_id` を省略すると、予約した時点の `DISCORD_CHANNEL_ID` を投稿先として保存します。別のチャンネルに送る場合は `channel_id` を渡します。送信状態と Discord のメッセージ ID は D1 の `discord_notifications` に保存します。ローカルで定期処理を試すには `pywrangler dev --local --test-scheduled` で起動し、`/cdn-cgi/handler/scheduled` を開きます。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/)

  対面活動の当日案内は、日本時間10時から1時間の間の Cron が当日開催の確定済みの対面活動を調べ、活動・開催日ごとに1件予約します（`services/activity_day_notifications.py`）。投稿先は `DISCORD_CHANNEL_ID` です。

  日程調整の受付開始は、調整回の登録と同じ一括処理で通知を1件予約します（`services/scheduling_open_notifications.py`）。日本時間12時までに開始した回は当日12時、12時を過ぎて開始した回は翌日12時に、回答画面のリンク（`{APP_ORIGIN}/adjust?cycle={調整回ID}`）と回答締切を投稿します。毎分の Cron は送信処理の前に、受付中かつ締切前でない回の通知を投稿せずに `failed`（`last_error` に「送信対象外」）とします。リンクの起点は `APP_ORIGIN`（本番は `wrangler.jsonc` の `env.production.vars`、ローカルは `backend/.dev.vars`）に設定し、`APP_ORIGIN` か `DISCORD_CHANNEL_ID` が未設定なら予約せずに受付だけを開始します。

- **Web Push** は `backend/.dev.vars.example` に VAPID の公開鍵・秘密鍵・連絡先の変数名を用意しています。通知送信を実装する段階で、送信用 TypeScript Worker と Service Binding を設定し、VAPID 秘密鍵は送信側の Worker Secret に登録します。スマートフォンでの検証は HTTPS で行い、iPhone ではホーム画面に追加したアプリを起動します。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) · [iPhone の Web Push](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)
