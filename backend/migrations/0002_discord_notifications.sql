-- Discord への投稿予約。対面活動と日程調整の通知で共用する。
-- next_attempt_at は pending では送信可能になる時刻、sending では処理中の期限を表す。
CREATE TABLE discord_notifications (
    id TEXT NOT NULL PRIMARY KEY,
    channel_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    send_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
    attempt_count INTEGER NOT NULL CHECK (attempt_count >= 0),
    next_attempt_at TEXT,
    lease_token TEXT,
    discord_message_id TEXT UNIQUE,
    sent_at TEXT,
    last_error TEXT,
    CHECK ((status = 'sent') = (discord_message_id IS NOT NULL AND sent_at IS NOT NULL)),
    CHECK ((status IN ('pending', 'sending')) = (next_attempt_at IS NOT NULL)),
    CHECK ((status = 'sending') = (lease_token IS NOT NULL))
) STRICT;

CREATE INDEX idx_discord_notifications_due
    ON discord_notifications (status, next_attempt_at);
