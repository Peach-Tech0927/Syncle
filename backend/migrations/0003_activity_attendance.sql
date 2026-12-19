-- 対面活動の当日案内に付ける出欠リアクションの状態。当日案内の通知1件につき1行。
-- reactions_added_at は Bot が「参加」「不参加」のリアクションを付け終えた時刻。
-- reaction_next_attempt_at は付与を再試行する時刻で、付け終えたか諦めた場合は NULL。
-- attending_count / absent_count は最後に投稿へ表示した件数（Bot 自身の分を除く）。
CREATE TABLE activity_attendance_polls (
    notification_id TEXT NOT NULL PRIMARY KEY REFERENCES discord_notifications (id),
    event_date TEXT NOT NULL,
    reactions_added_at TEXT,
    reaction_attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (reaction_attempt_count >= 0),
    reaction_next_attempt_at TEXT,
    attending_count INTEGER CHECK (attending_count >= 0),
    absent_count INTEGER CHECK (absent_count >= 0),
    tallied_at TEXT,
    last_error TEXT,
    CHECK (reactions_added_at IS NULL OR reaction_next_attempt_at IS NULL),
    CHECK ((attending_count IS NULL) = (absent_count IS NULL))
) STRICT;

CREATE INDEX idx_activity_attendance_polls_event_date
    ON activity_attendance_polls (event_date);
