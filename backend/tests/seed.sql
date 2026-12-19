-- 活動一覧と活動詳細のテストデータ。日時は UTC、local_date は日本時間。
INSERT INTO activities (id, kind, title, status, location_json) VALUES
    ('act_classroom', 'activity', '対面活動', 'confirmed', '{"venue":"9","room":"405"}'),
    ('act_no_room', 'activity', '教室未定の対面活動', 'completed', NULL),
    ('evt_multi_day', 'event', '地域交流フェスティバル', 'confirmed',
     '{"type":"external_venue","venue":"市民交流センター"}');

INSERT INTO activity_occurrences (id, activity_id, local_date, starts_at, ends_at) VALUES
    ('occ_classroom', 'act_classroom', '2027-02-20', '2027-02-20T08:00:00Z', '2027-02-20T11:00:00Z'),
    -- 日本時間では2月1日、UTC では1月31日に始まる。
    ('occ_no_room', 'act_no_room', '2027-02-01', '2027-01-31T15:30:00Z', '2027-01-31T17:00:00Z'),
    -- 月をまたぐイベント。3月の開催日は時刻未定。
    ('occ_multi_day_1', 'evt_multi_day', '2027-02-28', '2027-02-28T05:00:00Z', '2027-02-28T07:00:00Z'),
    ('occ_multi_day_2', 'evt_multi_day', '2027-03-01', NULL, NULL);

INSERT INTO calendar_notes (local_date, label) VALUES
    ('2027-02-08', '活動準備日'),
    ('2027-03-31', '年度末');

UPDATE activities SET
    description = '地域の団体と交流するイベントに参加します。',
    participant_note = '会場の正面入口に集合してください。',
    official_event_url = 'https://example.com/events/exchange-festival'
WHERE id = 'evt_multi_day';

-- act_no_room は共有カレンダーの連携対象外。
INSERT INTO calendar_event_syncs (occurrence_id, status, google_event_id, event_url, attempt_count) VALUES
    ('occ_classroom', 'pending', 'google_classroom', NULL, 0),
    ('occ_multi_day_1', 'registered', 'google_multi_day_1', 'https://calendar.google.com/calendar/event?eid=day1', 1),
    ('occ_multi_day_2', 'registered', 'google_multi_day_2', 'https://calendar.google.com/calendar/event?eid=day2', 1);

-- 学年暦から取り込んだ学校関係の予定（祝日授業日）。
INSERT INTO school_events (local_date, event_type, title, description, academic_year, source, source_url) VALUES
    ('2027-04-29', 'holiday_class', '祝日授業日', '昭和の日', 2027, 'seikei_calendar',
     'https://www.seikei.ac.jp/university/pdf/koyomi.pdf');
