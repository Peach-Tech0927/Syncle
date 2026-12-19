-- 連携を選択できなかった旧版の予約（next_attempt_at が NULL）は自動送信しない。
ALTER TABLE calendar_event_syncs ADD COLUMN last_error TEXT;
CREATE INDEX idx_calendar_syncs_due
    ON calendar_event_syncs (status, next_attempt_at, occurrence_id);
