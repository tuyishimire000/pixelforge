// Showcase management: access codes, teleop datasets, ego catalog summary.

import { useState } from "react";
import { Link } from "react-router-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  ExternalLink,
  Plus,
  Copy,
  Check,
  Trash2,
  ToggleLeft,
  ToggleRight,
  Info,
} from "lucide-react";
import { toast } from "sonner";
import {
  useShowcaseAccessCodes,
  useCreateShowcaseAccessCode,
  useUpdateShowcaseAccessCode,
  useDeleteShowcaseAccessCode,
  useShowcaseTeleopDatasets,
  useShowcaseEgoCatalogSummary,
  useToggleShowcaseDataset,
} from "@/lib/api/ego";

// ---------------------------------------------------------------------------
// Access Codes tab
// ---------------------------------------------------------------------------

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="icon"
      variant="ghost"
      className="h-7 w-7"
      onClick={() => {
        navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }}
      title="Copy code"
    >
      {copied ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
    </Button>
  );
}

function AccessCodesTab() {
  const { data: codes, isLoading } = useShowcaseAccessCodes();
  const createMutation = useCreateShowcaseAccessCode();
  const updateMutation = useUpdateShowcaseAccessCode();
  const deleteMutation = useDeleteShowcaseAccessCode();
  const [customerName, setCustomerName] = useState("");
  const [customCode, setCustomCode] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);

  const handleCreate = () => {
    if (!customerName.trim()) return;
    const payload: { customer_name: string; code?: string } = {
      customer_name: customerName.trim(),
    };
    if (customCode.trim()) payload.code = customCode.trim();
    createMutation.mutate(payload, {
      onSuccess: (data) => {
        setCustomerName("");
        setCustomCode("");
        toast.success(`Access code created for ${data.customer_name}`);
      },
    });
  };

  const handleToggleActive = (id: string, currentlyActive: boolean) => {
    updateMutation.mutate(
      { accessId: id, is_active: !currentlyActive },
      {
        onSuccess: () =>
          toast.success(currentlyActive ? "Code deactivated" : "Code activated"),
        onError: (err) => toast.error(err.message),
      },
    );
  };

  const handleDelete = () => {
    if (!deleteTarget) return;
    deleteMutation.mutate(deleteTarget, {
      onSuccess: () => {
        toast.success("Access code deleted");
        setDeleteTarget(null);
      },
      onError: (err) => toast.error(err.message),
    });
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Access Codes</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* Create new code */}
        <div className="flex gap-2">
          <Input
            placeholder="Customer name"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleCreate()}
            className="flex-1"
          />
          <Input
            placeholder="Custom code (optional)"
            value={customCode}
            onChange={(e) => setCustomCode(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleCreate()}
            className="flex-1"
          />
          <Button
            size="sm"
            onClick={handleCreate}
            disabled={!customerName.trim() || createMutation.isPending}
          >
            <Plus className="w-4 h-4" />
            Create
          </Button>
        </div>

        {/* Codes table */}
        {isLoading ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : codes && codes.length > 0 ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Customer</TableHead>
                <TableHead>Code</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Created</TableHead>
                <TableHead>Last Used</TableHead>
                <TableHead className="w-24">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {codes.map((c) => (
                <TableRow key={c.id} className={!c.is_active ? "opacity-50" : ""}>
                  <TableCell className="font-medium">{c.customer_name}</TableCell>
                  <TableCell>
                    {c.code_plaintext ? (
                      <div className="flex items-center gap-1">
                        <code className="text-xs font-mono">{c.code_plaintext}</code>
                        <CopyButton text={c.code_plaintext} />
                      </div>
                    ) : (
                      <code className="text-xs font-mono text-muted-foreground">
                        {c.code_prefix}...
                      </code>
                    )}
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant="inline"
                      className={
                        c.is_active
                          ? "bg-emerald-500/10 text-emerald-600"
                          : "bg-muted text-muted-foreground"
                      }
                    >
                      {c.is_active ? "Active" : "Inactive"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground tabular-nums">
                    {new Date(c.created_at).toLocaleDateString()}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground tabular-nums">
                    {c.last_used_at
                      ? new Date(c.last_used_at).toLocaleDateString()
                      : "Never"}
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-1">
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-7 w-7"
                        onClick={() => handleToggleActive(c.id, c.is_active)}
                        disabled={updateMutation.isPending}
                        title={c.is_active ? "Deactivate" : "Activate"}
                      >
                        {c.is_active ? (
                          <ToggleRight className="w-4 h-4" />
                        ) : (
                          <ToggleLeft className="w-4 h-4 text-muted-foreground" />
                        )}
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-7 w-7 text-destructive hover:text-destructive"
                        onClick={() => setDeleteTarget(c.id)}
                        title="Delete"
                      >
                        <Trash2 className="w-4 h-4" />
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-muted-foreground">No access codes</p>
        )}

        {/* Delete confirmation */}
        <AlertDialog
          open={!!deleteTarget}
          onOpenChange={(open) => !open && setDeleteTarget(null)}
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete access code?</AlertDialogTitle>
              <AlertDialogDescription>
                This will permanently revoke access for this customer. This action
                cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                onClick={handleDelete}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                Delete
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Teleop Datasets tab
// ---------------------------------------------------------------------------

function formatBytes(bytes: number | null): string {
  if (!bytes) return "-";
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

function formatDuration(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function TeleopDatasetsTab() {
  const { data: datasets, isLoading } = useShowcaseTeleopDatasets();
  const toggleMutation = useToggleShowcaseDataset();

  const showcaseCount = datasets?.filter((d) => d.is_showcase).length ?? 0;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base flex items-center justify-between">
          Teleop Datasets
          {datasets && (
            <span className="text-xs font-normal text-muted-foreground">
              {showcaseCount} of {datasets.length} showcased
            </span>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : datasets && datasets.length > 0 ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Task</TableHead>
                <TableHead className="text-right">Episodes</TableHead>
                <TableHead className="text-right">Duration</TableHead>
                <TableHead className="text-right">Size</TableHead>
                <TableHead className="text-center">Showcase</TableHead>
                <TableHead>Created</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {datasets.map((d) => (
                <TableRow key={d.id}>
                  <TableCell>
                    <Link
                      to={`/tasks/${d.task_id}`}
                      className="font-medium hover:underline"
                    >
                      {d.task_name}
                    </Link>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {d.total_episodes.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatDuration(d.total_duration_secs)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatBytes(d.total_bytes)}
                  </TableCell>
                  <TableCell className="text-center">
                    <Checkbox
                      checked={d.is_showcase}
                      onCheckedChange={(checked) => {
                        toggleMutation.mutate(
                          {
                            taskId: d.task_id,
                            datasetId: d.id,
                            is_showcase: !!checked,
                          },
                          {
                            onSuccess: () =>
                              toast.success(
                                checked
                                  ? "Added to showcase"
                                  : "Removed from showcase",
                              ),
                            onError: (err) => toast.error(err.message),
                          },
                        );
                      }}
                      disabled={toggleMutation.isPending}
                    />
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground tabular-nums">
                    {new Date(d.created_at).toLocaleDateString()}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-muted-foreground">
            No ready datasets. Aggregate a task dataset first.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Ego Catalog tab
// ---------------------------------------------------------------------------

function EgoCatalogTab() {
  const { data, isLoading } = useShowcaseEgoCatalogSummary();

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base flex items-center justify-between">
          Ego Catalog
          {data && (
            <span className="text-xs font-normal text-muted-foreground">
              {data.total_segments.toLocaleString()} segments
            </span>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex items-start gap-2 p-3 rounded-lg bg-muted/50 text-xs text-muted-foreground">
          <Info className="w-4 h-4 shrink-0 mt-0.5" />
          Ego segments appear in the showcase automatically when they have overlay
          or RRD outputs from the processing pipeline.
        </div>

        {isLoading ? (
          <div className="space-y-2">
            {[1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : data && data.categories.length > 0 ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Category</TableHead>
                <TableHead className="text-right">Segments</TableHead>
                <TableHead className="text-right">Duration</TableHead>
                <TableHead className="text-right">Overlay</TableHead>
                <TableHead className="text-right">RRD</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.categories.map((c) => (
                <TableRow key={c.name}>
                  <TableCell className="font-medium capitalize">
                    {c.name}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {c.segment_count.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {formatDuration(c.total_duration_s)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {c.has_overlay.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {c.has_rrd.toLocaleString()}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-muted-foreground">
            No showcase-ready segments yet.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export function ShowcaseManagementPage() {
  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Showcase</h1>
        <a
          href="https://data.verlet.co"
          target="_blank"
          rel="noopener noreferrer"
          className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1"
        >
          data.verlet.co <ExternalLink className="w-3 h-3" />
        </a>
      </div>

      <Tabs defaultValue="access-codes">
        <TabsList>
          <TabsTrigger value="access-codes">Access Codes</TabsTrigger>
          <TabsTrigger value="teleop">Teleop Datasets</TabsTrigger>
          <TabsTrigger value="ego">Ego Catalog</TabsTrigger>
        </TabsList>

        <TabsContent value="access-codes">
          <AccessCodesTab />
        </TabsContent>
        <TabsContent value="teleop">
          <TeleopDatasetsTab />
        </TabsContent>
        <TabsContent value="ego">
          <EgoCatalogTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
