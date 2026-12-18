export const calendarNotes = [
  { local_date: "2026-11-02", label: "避難訓練" },
  { local_date: "2026-11-03", label: "文化の日" },
  { local_date: "2026-11-20", label: "欅祭準備日" },
];

export const activities = [
  {
    id: "act-1",
    kind: "in_person",
    title: "対面活動",
    status: "published",
    location_json: { building: "9号館", room: "405号室" },
    notice: "会場や持ち物は運営からのお知らせを確認してください。",
    links: [
      { label: "ダミー1", url: "https://example.com/1" },
      { label: "ダミー2", url: "https://example.com/2" },
    ],
  },
  {
    id: "act-2",
    kind: "event",
    title: "欅祭",
    status: "published",
    location_json: null,
    notice: null,
    links: [],
  },
];

export const activityOccurrences = [
  {
    id: "occ-1",
    activity_id: "act-1",
    local_date: "2026-11-02",
    starts_at: "17:00",
    ends_at: "20:00",
  },
  {
    id: "occ-2",
    activity_id: "act-1",
    local_date: "2026-11-10",
    starts_at: "17:00",
    ends_at: "20:00",
  },
  {
    id: "occ-3",
    activity_id: "act-2",
    local_date: "2026-11-21",
    starts_at: null,
    ends_at: null,
  },
  {
    id: "occ-4",
    activity_id: "act-2",
    local_date: "2026-11-22",
    starts_at: null,
    ends_at: null,
  },
];
