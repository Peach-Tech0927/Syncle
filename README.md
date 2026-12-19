# 対面活動自動化 bot

対面活動の日程調整と通知を自動化する Web アプリケーションです。

## 主な機能

- 活動一覧・詳細の閲覧
- 運営メンバーによる活動の日程登録
- 日程調整と回答の集計
- Discord への通知
- 共有 Google カレンダーへの予定登録
- 学年暦の取り込み

## 技術構成

| 領域 | 技術 |
| --- | --- |
| フロントエンド | React Router |
| バックエンド | FastAPI |
| 実行環境 | Cloudflare Workers |
| データベース | Cloudflare D1 |
| 定期実行 | Cron Triggers |

## 公開ページ

[活動一覧を開く](https://circle-battle-team-a.peach-tech.dev/check)

## ローカル起動

Node.js 22.12 以上、Python 3.13 以上、uv 0.13.4 以上が必要です。

リポジトリのルートから実行します。

```sh
(cd frontend && npm ci && npm run build)
cd backend
uv sync --locked
uv run --locked pywrangler d1 migrations apply DB --local
uv run --locked pywrangler dev --local
```

起動後、[http://127.0.0.1:8787/](http://127.0.0.1:8787/) を開きます。

## ドキュメント

詳しい手順は [GitHub Wiki](../../wiki) を参照してください。

- [開発環境の構築](../../wiki/開発環境の構築)
- [プロジェクト構成](../../wiki/プロジェクト構成)
- [テストと CI](../../wiki/テストとCI)
- [デプロイ手順](../../wiki/デプロイ手順)
- [運営メンバーの管理](../../wiki/運営メンバーの管理)
- [Google カレンダー連携](../../wiki/Googleカレンダー連携)
- [Discord 通知](../../wiki/Discord通知)
- [学年暦の取り込み](../../wiki/学年暦の取り込み)
- [定期実行と Web Push](../../wiki/定期実行とWeb-Push)
- [運用時のトラブル対応](../../wiki/運用時のトラブル対応)