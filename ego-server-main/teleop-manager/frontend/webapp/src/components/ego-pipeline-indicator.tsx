import { CheckCircle, XCircle, Loader2, Circle } from "lucide-react";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import type { EgoEpisode, EgoEpisodeStatus } from "@/lib/types";

type StepState = "done" | "active" | "failed" | "pending";

interface PipelineStep {
  label: string;
  state: StepState;
  detail?: string;
}

function deriveSteps(episode: EgoEpisode): PipelineStep[] {
  const s = episode.status as EgoEpisodeStatus;
  const ps = episode.proxy_status;

  const uploadDone = s !== "uploading";

  const proxyFailed = ps === "failed";
  const proxyDone = ps === "ready";
  const proxyActive = ps === "generating";

  function uploadState(): StepState {
    if (s === "uploading") return "active";
    return "done";
  }

  function proxyState(): StepState {
    if (proxyDone) return "done";
    if (proxyActive) return "active";
    if (proxyFailed) return "failed";
    if (uploadDone) return "pending";
    return "pending";
  }

  const pState = proxyState();

  return [
    {
      label: "Upload",
      state: uploadState(),
      detail: episode.s3_key ? `R2: ${episode.s3_key}` : undefined,
    },
    {
      label: "Browser Video",
      state: pState,
      detail:
        pState === "failed"
          ? episode.failure_reason ?? "Unknown error"
          : pState === "done"
            ? "Browser-playable proxy MP4 ready"
            : pState === "active"
              ? "Building browser proxy video..."
              : undefined,
    },
  ];
}

const stateIcon: Record<StepState, React.ReactNode> = {
  done: <CheckCircle className="size-4 text-emerald-500" />,
  active: <Loader2 className="size-4 text-blue-500 animate-spin" />,
  failed: <XCircle className="size-4 text-destructive" />,
  pending: <Circle className="size-4 text-muted-foreground/40" />,
};

const stateColor: Record<StepState, string> = {
  done: "text-emerald-600 dark:text-emerald-400",
  active: "text-blue-600 dark:text-blue-400",
  failed: "text-destructive",
  pending: "text-muted-foreground/60",
};

const connectorColor: Record<StepState, string> = {
  done: "bg-emerald-500",
  active: "bg-blue-500",
  failed: "bg-destructive",
  pending: "bg-muted-foreground/20",
};

export function EgoPipelineIndicator({
  episode,
}: {
  episode: EgoEpisode;
}) {
  const steps = deriveSteps(episode);

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex items-center gap-0">
        {steps.map((step, i) => (
          <div key={step.label} className="flex items-center">
            {i > 0 && (
              <div
                className={`h-0.5 w-6 ${connectorColor[step.state === "pending" ? "pending" : steps[i - 1].state]}`}
              />
            )}
            <Tooltip>
              <TooltipTrigger asChild>
                <div className="flex items-center gap-1.5 cursor-default">
                  {stateIcon[step.state]}
                  <span className={`text-xs font-medium ${stateColor[step.state]}`}>
                    {step.label}
                  </span>
                </div>
              </TooltipTrigger>
              <TooltipContent side="bottom" className="max-w-xs">
                <p className="font-medium">{step.label}</p>
                {step.detail && (
                  <p className="text-xs text-muted-foreground mt-1 break-all">
                    {step.detail}
                  </p>
                )}
              </TooltipContent>
            </Tooltip>
          </div>
        ))}
      </div>
    </TooltipProvider>
  );
}

export function EgoPipelineCompact({
  episode,
}: {
  episode: EgoEpisode;
}) {
  const steps = deriveSteps(episode);
  const failedSteps = steps.filter((s) => s.state === "failed");
  const activeSteps = steps.filter((s) => s.state === "active");
  const doneCount = steps.filter((s) => s.state === "done").length;

  if (failedSteps.length > 0) {
    return (
      <TooltipProvider delayDuration={200}>
        <Tooltip>
          <TooltipTrigger asChild>
            <div className="flex items-center gap-1 text-destructive">
              <XCircle className="size-3.5" />
              <span className="text-xs">{failedSteps[0].label}</span>
            </div>
          </TooltipTrigger>
          <TooltipContent>
            <p className="text-xs">{failedSteps[0].detail ?? "Failed"}</p>
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>
    );
  }

  if (activeSteps.length > 0) {
    return (
      <div className="flex items-center gap-1 text-blue-500">
        <Loader2 className="size-3.5 animate-spin" />
        <span className="text-xs">{activeSteps[0].label}...</span>
      </div>
    );
  }

  if (doneCount === steps.length) {
    return (
      <div className="flex items-center gap-1 text-emerald-500">
        <CheckCircle className="size-3.5" />
        <span className="text-xs">Complete</span>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-1">
      {steps.map((step) => (
        <div
          key={step.label}
          className={`size-2 rounded-full ${
            step.state === "done"
              ? "bg-emerald-500"
              : step.state === "active"
                ? "bg-blue-500"
                : "bg-muted-foreground/30"
          }`}
        />
      ))}
    </div>
  );
}
