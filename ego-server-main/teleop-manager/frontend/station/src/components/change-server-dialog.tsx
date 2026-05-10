/**
 * Dialog for changing the API server URL after initial setup.
 *
 * Allows the operator to enter a new URL, test connectivity, and persist
 * the change to the identity config. A restart is required for the new
 * URL to take full effect (heartbeat, sync loops, etc.).
 */

import { useState, useCallback, useEffect } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { commands } from "@/lib/tauri";
import { errorMessage } from "@/lib/utils";
import { Loader2, Wifi, WifiOff } from "lucide-react";

export function ChangeServerDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [apiUrl, setApiUrl] = useState("");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<"idle" | "success" | "error">(
    "idle"
  );
  const [testError, setTestError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  // Pre-populate with the actual persisted API URL when dialog opens
  useEffect(() => {
    if (open) {
      setSaved(false);
      setTestResult("idle");
      setTestError(null);
      commands
        .getConfiguredApiUrl()
        .then((url) => {
          if (url) setApiUrl(url);
        })
        .catch(() => {});
    }
  }, [open]);

  const testConnection = useCallback(async () => {
    setTesting(true);
    setTestResult("idle");
    setTestError(null);

    try {
      const url = apiUrl.replace(/\/+$/, "");
      const response = await fetch(`${url}/health`, {
        method: "GET",
        signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) {
        setTestResult("error");
        setTestError(`API returned status ${response.status}`);
        return;
      }
      // Verify this is the cloud API, not a facility API.
      const body = await response.json();
      if (body.facility_id) {
        setTestResult("error");
        setTestError("This is a facility API, not the cloud API. Use the Storage tab for facility connections.");
        return;
      }
      setTestResult("success");
    } catch (err) {
      setTestResult("error");
      setTestError(
        err instanceof Error ? err.message : "Connection failed"
      );
    } finally {
      setTesting(false);
    }
  }, [apiUrl]);

  const handleSave = useCallback(async () => {
    setSaving(true);
    try {
      await commands.updateApiUrl(apiUrl.replace(/\/+$/, ""));
      setSaved(true);
    } catch (err) {
      setTestResult("error");
      setTestError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }, [apiUrl]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Change API Server</DialogTitle>
          <DialogDescription>
            Update the URL of the Teleop Manager API this station connects to.
            A restart is required for the change to take full effect.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-3 mt-3">
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="server-url"
              className="text-[12px] font-medium text-muted-foreground"
            >
              API URL
            </label>
            <Input
              id="server-url"
              type="url"
              placeholder="http://10.0.1.5:8000"
              value={apiUrl}
              onChange={(e) => {
                setApiUrl(e.target.value);
                setTestResult("idle");
                setTestError(null);
                setSaved(false);
              }}
              disabled={saving}
            />
          </div>

          {testResult === "success" && !saved && (
            <Alert variant="success">
              <AlertDescription className="flex items-center gap-1.5">
                <Wifi className="size-3.5" />
                Connected successfully
              </AlertDescription>
            </Alert>
          )}

          {testResult === "error" && testError && (
            <Alert variant="error">
              <AlertDescription className="flex items-center gap-1.5">
                <WifiOff className="size-3.5" />
                {testError}
              </AlertDescription>
            </Alert>
          )}

          {saved && (
            <Alert variant="success">
              <AlertDescription>
                Server URL updated. Restart the app to connect to the new
                server.
              </AlertDescription>
            </Alert>
          )}
        </div>

        <DialogFooter>
          <Button
            variant="outline"
            onClick={testConnection}
            disabled={testing || saving || !apiUrl.trim()}
          >
            {testing ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Testing...
              </>
            ) : (
              "Test Connection"
            )}
          </Button>
          <Button
            onClick={handleSave}
            disabled={testResult !== "success" || saving || saved}
          >
            {saving ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Saving...
              </>
            ) : saved ? (
              "Saved"
            ) : (
              "Save"
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
