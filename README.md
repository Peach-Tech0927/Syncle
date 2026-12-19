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

ローカル D1 は Wrangler が用意します。`backend/wrangler.jsonc` の `database_id` はローカル用の仮 ID です。本番へデプロイするときは Cloudflare で作成した D1 の ID に置き換えます。 [D1 のローカル開発](https://developers.cloudflare.com/d1/best-practices/local-development/)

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

Worker の環境変数に次の2つを設定します。ローカルでは `backend/.dev.vars` を使います。

- `CF_ACCESS_ISSUER` はチームの発行者 URL（例 `https://team.cloudflareaccess.com`、末尾のスラッシュなし）
- `CF_ACCESS_AUD` は対象の Access アプリケーションの Audience タグ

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

- **Cron Triggers** は `backend/wrangler.jsonc` の `triggers.crons` で毎分実行します。日程調整ジョブは同じスケジュール処理（`backend/src/scheduled.py`）から呼び出し、締切は日本時間（`Asia/Tokyo`）で判定します。 [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)

- **対面活動の自動受付** は日本時間の毎月10日09:05から19日23:59:59まで、翌月の調整回が未作成なら開始を試みます。`backend/wrangler.jsonc` の `vars.SCHEDULING_EXCLUDED_DATES` に、祝日や休館日を `"2027-01-01,2027-01-11"` のように日本時間の日付で指定します。空文字は除外日の指定なしです。設定が不正な場合は自動受付を見送り、ログに理由を記録します。開始済みの調整回には、設定変更後も受付開始時の候補日時と回答対象者が残ります。

- **Discord 通知** は Cron が送信予定時刻を迎えた通知を投稿します。Bot トークンは Worker Secret `DISCORD_BOT_TOKEN`（`uv run --locked pywrangler secret put DISCORD_BOT_TOKEN`）に、既定の投稿先のチャンネル ID は `DISCORD_CHANNEL_ID` に設定します。ローカルでは `backend/.dev.vars` を使い、トークンが未設定なら送信しません。Bot には投稿先チャンネルの「チャンネルを見る」「メッセージを送信」「メッセージ履歴を読む」の権限が必要です（履歴は、タイムアウト後に投稿済みかどうかを照合するために読みます）。照合のため、投稿の最終行に通知の識別子（`-# 通知 xxxxxxxxxxxx`）が小さく表示されます。

  通知は `services.discord_notifications.enqueue_notification(env, 通知ID, 本文, 送信日時)` で予約します。`channel_id` を省略すると、予約した時点の `DISCORD_CHANNEL_ID` を投稿先として保存します。別のチャンネルに送る場合は `channel_id` を渡します。送信状態と Discord のメッセージ ID は D1 の `discord_notifications` に保存します。ローカルで定期処理を試すには `pywrangler dev --local --test-scheduled` で起動し、`/cdn-cgi/handler/scheduled` を開きます。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/)

- **Web Push** は `backend/.dev.vars.example` に VAPID の公開鍵・秘密鍵・連絡先の変数名を用意しています。通知送信を実装する段階で、送信用 TypeScript Worker と Service Binding を設定し、VAPID 秘密鍵は送信側の Worker Secret に登録します。スマートフォンでの検証は HTTPS で行い、iPhone ではホーム画面に追加したアプリを起動します。 [Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) · [iPhone の Web Push](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)
