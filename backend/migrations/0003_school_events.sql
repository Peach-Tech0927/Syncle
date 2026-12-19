-- 大学の学年暦などから取り込む学校関係の予定。月間一覧では calendar_notes と同じ注記として返す。
-- event_type は予定の種類（holiday_class は祝日授業日）、source は取り込み元（seikei_calendar は成蹊大学の学年暦 PDF）。
-- 取り込み元ごとに同じ日付・種類の予定は1件とし、再実行では内容が変わった行だけを更新する。
CREATE TABLE school_events (
    local_date TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('holiday_class')),
    title TEXT NOT NULL,
    description TEXT,
    academic_year INTEGER NOT NULL,
    source TEXT NOT NULL,
    source_url TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (local_date, event_type, source)
) STRICT;
