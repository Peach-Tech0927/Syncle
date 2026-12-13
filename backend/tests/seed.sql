-- 月間一覧のテストデータ。日時は UTC、local_date は日本時間。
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
