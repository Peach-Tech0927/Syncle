export type CycleStatus =
  "collecting" | "processing" | "aggregated" | "no_match";

export type Progress = {
  submitted: number;
  total: number;
};

export type Candidate = {
  id: string;
  starts_at: string;
  ends_at: string;
};

export type MyResponse = {
  available_candidate_ids: string[];
  submitted_at: string;
};

export type Cycle = {
  id: string;
  kind: "activity";
  title: string;
  status: CycleStatus;
  target_month: string;
  answer_deadline_at: string;
  decision_deadline_at: string;
  candidates: Candidate[];
  progress: Progress;
  my_response: MyResponse | null;
};
