// QC filter options for dataset aggregation.

export type QcFilterValue = "approved_only" | "passed" | "none";

export const QC_FILTER_OPTIONS: { value: QcFilterValue; label: string; description: string }[] = [
  {
    value: "approved_only",
    label: "Approved Only",
    description: "Only episodes explicitly approved in QC",
  },
  {
    value: "passed",
    label: "Passed QC",
    description: "Approved + needs-review episodes",
  },
  {
    value: "none",
    label: "All Episodes",
    description: "All completed episodes, skip QC check",
  },
];

export const QC_FILTER_LABELS: Record<string, string> = {
  approved_only: "Approved Only",
  passed: "Passed QC",
  none: "All Episodes",
};
