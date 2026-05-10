// Read-only eval configuration card for model_eval tasks.

import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useModel } from "@/lib/api/models";
import { DetailSection } from "@/components/tasks/detail-section";
import type { Task } from "@/lib/types";

export function EvalConfigCard({ task }: { task: Task }) {
  const { data: evalModel } = useModel(task.model_id ?? null);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Eval Configuration</CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {task.description && (
          <DetailSection label="Description">
            <p className="text-sm text-foreground leading-relaxed">{task.description}</p>
          </DetailSection>
        )}

        <DetailSection label="Model">
          {evalModel ? (
            <div className="flex items-center gap-2">
              <Link
                to={`/models/${evalModel.id}`}
                className="text-sm font-medium text-highlight hover:underline"
              >
                {evalModel.name}
              </Link>
              {evalModel.version && (
                <span className="text-xs text-muted-foreground">v{evalModel.version}</span>
              )}
              <Badge variant="inline">{evalModel.model_type}</Badge>
            </div>
          ) : task.model_id ? (
            <span className="text-sm text-muted-foreground">Loading...</span>
          ) : (
            <span className="text-sm text-muted-foreground">No model assigned</span>
          )}
        </DetailSection>

        {task.eval_criteria && (
          <DetailSection label="Eval Criteria">
            <div className="space-y-2 text-sm">
              {(task.eval_criteria as Record<string, unknown>).trial_timeout_secs != null && (
                <p>
                  <span className="text-muted-foreground">Timeout:</span>{" "}
                  {String((task.eval_criteria as Record<string, unknown>).trial_timeout_secs)}s
                </p>
              )}
              {Array.isArray((task.eval_criteria as Record<string, unknown>).custom_dimensions) &&
                ((task.eval_criteria as Record<string, unknown>).custom_dimensions as Array<{ key: string; name: string; description: string }>).length > 0 && (
                <div>
                  <span className="text-muted-foreground">Custom dimensions:</span>
                  <div className="flex flex-wrap gap-1.5 mt-1">
                    {((task.eval_criteria as Record<string, unknown>).custom_dimensions as Array<{ key: string; name: string; description: string }>).map((d) => (
                      <Badge key={d.key} variant="inline" title={d.description}>
                        {d.name}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </DetailSection>
        )}

        {task.setup_notes && (
          <DetailSection label="Setup Notes">
            <p className="text-sm text-foreground whitespace-pre-wrap">{task.setup_notes}</p>
          </DetailSection>
        )}
      </CardContent>
    </Card>
  );
}
