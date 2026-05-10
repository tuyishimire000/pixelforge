import { Badge } from "@/components/ui/badge";
import type { QcDetail } from "@/lib/api/me";

function statusBadge(status: string) {
  switch (status) {
    case "approved":
      return <Badge variant="inline" className="bg-green-100 text-green-800">✓ approved</Badge>;
    case "needs_review":
      return <Badge variant="inline" className="bg-blue-100 text-blue-800">🔍 needs review</Badge>;
    case "rejected":
      return <Badge variant="inline" className="bg-red-100 text-red-800">✗ rejected</Badge>;
    case "flagged":
      return <Badge variant="inline" className="bg-orange-100 text-orange-800">🚩 flagged</Badge>;
    default:
      return <Badge variant="inline" className="bg-gray-100 text-gray-800">⏳ {status}</Badge>;
  }
}

interface FlagItem {
  label: string;
  value: string;
  severity: "warning" | "error" | "info";
}

function getFlags(qc: QcDetail): FlagItem[] {
  const flags: FlagItem[] = [];

  if (qc.dropped_frames != null && qc.dropped_frames > 0)
    flags.push({ label: "Dropped frames", value: String(qc.dropped_frames), severity: "warning" });
  if (qc.frozen_frame_count != null && qc.frozen_frame_count > 0)
    flags.push({ label: "Frozen frames", value: String(qc.frozen_frame_count), severity: "warning" });
  if (qc.idle_frame_count != null && qc.idle_frame_count > 5)
    flags.push({ label: "Idle frames", value: String(qc.idle_frame_count), severity: "warning" });
  if (qc.manifest_verified === false)
    flags.push({ label: "Manifest mismatch", value: "failed", severity: "error" });
  if (qc.video_frame_aligned === false)
    flags.push({ label: "Video misaligned", value: "failed", severity: "error" });
  if (qc.duration_zscore != null && Math.abs(qc.duration_zscore) > 2)
    flags.push({ label: "Unusual duration", value: `z=${qc.duration_zscore.toFixed(1)}`, severity: "warning" });
  if (qc.hz_variance != null && qc.hz_variance > 0.1)
    flags.push({ label: "Hz variance", value: qc.hz_variance.toFixed(3), severity: "warning" });

  return flags;
}

const severityColor = {
  warning: "bg-yellow-100 text-yellow-800",
  error: "bg-red-100 text-red-800",
  info: "bg-blue-100 text-blue-700",
};

export function QcFeedback({ qc }: { qc: QcDetail }) {
  const flags = getFlags(qc);

  return (
    <div className="space-y-3 py-2">
      <div className="flex items-center gap-3">
        {statusBadge(qc.status)}
        {qc.alignment_score != null && (
          <span className="text-sm text-muted-foreground">
            Score: <span className="font-mono font-medium">{qc.alignment_score.toFixed(2)}</span>
          </span>
        )}
      </div>

      {flags.length > 0 && (
        <div>
          <p className="text-xs font-medium text-muted-foreground mb-1.5">Flags</p>
          <div className="flex flex-wrap gap-1.5">
            {flags.map((f) => (
              <Badge key={f.label} variant="inline" className={`text-xs ${severityColor[f.severity]}`}>
                {f.label}: {f.value}
              </Badge>
            ))}
          </div>
        </div>
      )}

      {qc.notes && (
        <div>
          <p className="text-xs font-medium text-muted-foreground mb-1">Reviewer Notes</p>
          <p className="text-sm bg-muted rounded-md p-2">{qc.notes}</p>
        </div>
      )}

      {qc.reviewed_at && (
        <p className="text-xs text-muted-foreground">
          Reviewed: {new Date(qc.reviewed_at).toLocaleString()}
        </p>
      )}
    </div>
  );
}
