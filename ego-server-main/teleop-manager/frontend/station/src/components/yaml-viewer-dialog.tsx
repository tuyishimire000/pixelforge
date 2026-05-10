/**
 * YAML viewer dialog — displays the generated Dora dataflow YAML
 * and node list for the current session.
 */

import { useEffect, useState } from "react";
import { useSessionStore } from "@/stores/sessionStore";
import { commands } from "@/lib/tauri";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Copy, Check, Network } from "lucide-react";

interface YamlViewerDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function YamlViewerDialog({ open, onOpenChange }: YamlViewerDialogProps) {
  const fetchSessionYaml = useSessionStore((s) => s.fetchSessionYaml);
  const sessionYaml = useSessionStore((s) => s.sessionYaml);

  const [nodeList, setNodeList] = useState<string[]>([]);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open) return;
    fetchSessionYaml();
    commands.getNodeList().then(setNodeList).catch(() => setNodeList([]));
  }, [open, fetchSessionYaml]);

  const handleCopy = async () => {
    if (!sessionYaml) return;
    await navigator.clipboard.writeText(sessionYaml);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[80vh] flex flex-col">
        <DialogHeader>
          <DialogTitle>Session Dataflow YAML</DialogTitle>
          <DialogDescription>
            Generated configuration for the current Dora session.
          </DialogDescription>
        </DialogHeader>

        {/* Node list */}
        {nodeList.length > 0 && (
          <div className="flex items-start gap-2 text-[12px]">
            <Network className="size-3.5 text-muted-foreground shrink-0 mt-0.5" />
            <div className="flex flex-wrap gap-1.5">
              {nodeList.map((node) => (
                <span
                  key={node}
                  className="inline-flex items-center rounded-md bg-secondary px-2 py-0.5 text-[11px] font-mono text-secondary-foreground"
                >
                  {node}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* YAML content */}
        <div className="flex-1 min-h-0 overflow-auto rounded-lg border border-border bg-secondary/50">
          {sessionYaml ? (
            <pre className="p-4 text-[12px] font-mono leading-relaxed whitespace-pre-wrap break-words text-foreground">
              {sessionYaml}
            </pre>
          ) : (
            <p className="p-4 text-sm text-muted-foreground">
              No YAML available. Session may not be running.
            </p>
          )}
        </div>

        {/* Copy button */}
        <div className="flex justify-end">
          <Button
            variant="outline"
            size="sm"
            onClick={handleCopy}
            disabled={!sessionYaml}
          >
            {copied ? (
              <Check className="size-3.5 text-emerald-500" />
            ) : (
              <Copy className="size-3.5" />
            )}
            {copied ? "Copied" : "Copy YAML"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
