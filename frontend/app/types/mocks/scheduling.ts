import type { Cycle } from "../types/type";

export const mockCycle: Cycle = {
  id: "sch_202701",
  kind: "activity",
  title: "2027年1月の対面活動",
  status: "collecting",
  target_month: "2027-01",
  answer_deadline_at: "2026-12-19T23:59:59+09:00",
  decision_deadline_at: "2026-12-20T23:59:59+09:00",
  candidates: [
    {
      id: "cand_16",
      starts_at: "2027-01-16T14:00:00+09:00",
      ends_at: "2027-01-16T16:00:00+09:00",
    },
    {
      id: "cand_23",
      starts_at: "2027-01-23T14:00:00+09:00",
      ends_at: "2027-01-23T16:00:00+09:00",
    },
    {
      id: "cand_24",
      starts_at: "2027-01-24T14:00:00+09:00",
      ends_at: "2027-01-24T16:00:00+09:00",
    },
  ],
  progress: { submitted: 0, total: 5 },
  my_response: null,
};
