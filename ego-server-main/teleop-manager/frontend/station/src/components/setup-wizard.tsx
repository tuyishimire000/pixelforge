/**
 * Multi-step setup wizard for first-launch station registration.
 *
 * Steps:
 *   1. API Connection -- enter + test API URL
 *   2. Station Identity -- enter name, generate keypair, register
 *   3. Storage Check -- verify R2/S3 credentials, auto-provision, or enter manually
 *
 * Facility enrollment is available in Settings > Storage for LAN deployments.
 *
 * After all steps (or skip), onComplete fires and the auth gate transitions
 * to the pending-approval screen.
 */

import { useState, useCallback, useEffect } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { useAuthStore } from "@/stores/authStore";
import { VerletLogo } from "@/components/verlet-logo";
import { commands } from "@/lib/tauri";
import { errorMessage } from "@/lib/utils";
import {
  Loader2,
  Wifi,
  Fingerprint,
  CheckCircle2,
  XCircle,
  CloudUpload,
  ArrowLeft,
  ArrowRight,
} from "lucide-react";

// ---------------------------------------------------------------------------
// Step indicator
// ---------------------------------------------------------------------------

const STEPS = ["API", "Identity", "Storage"] as const;

function StepIndicator({ current }: { current: number }) {
  return (
    <div className="flex items-center justify-center gap-2 mb-6">
      {STEPS.map((label, idx) => {
        const step = idx + 1;
        const isActive = step === current;
        const isDone = step < current;
        return (
          <div key={label} className="flex items-center gap-2">
            {idx > 0 && (
              <div
                className={`h-px w-8 transition-colors ${
                  isDone ? "bg-highlight" : "bg-border"
                }`}
              />
            )}
            <div className="flex items-center gap-1.5">
              <div
                className={`flex size-6 shrink-0 aspect-square items-center justify-center rounded-full text-[11px] font-medium transition-colors ${
                  isActive
                    ? "bg-highlight text-highlight-foreground"
                    : isDone
                      ? "bg-highlight/20 text-highlight"
                      : "bg-muted text-muted-foreground"
                }`}
              >
                {isDone ? (
                  <CheckCircle2 className="size-3.5" />
                ) : (
                  step
                )}
              </div>
              <span
                className={`text-[12px] ${
                  isActive ? "text-foreground font-medium" : "text-muted-foreground"
                }`}
              >
                {label}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Step 1: API Connection
// ---------------------------------------------------------------------------

function StepApiConnection({
  initialUrl,
  onNext,
}: {
  initialUrl?: string;
  onNext: (apiUrl: string) => void;
}) {
  const [apiUrl, setApiUrl] = useState(initialUrl || "http://localhost:8000");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<
    "idle" | "success" | "error"
  >("idle");
  const [testError, setTestError] = useState<string | null>(null);

  // Pre-populate from TELEOP_API_URL env var (set by setup-station.sh),
  // but skip if we already have an initialUrl (e.g. user navigated back).
  useEffect(() => {
    if (initialUrl) return;
    commands.getEnvApiUrl().then((url) => {
      if (url) {
        setApiUrl(url);
      }
    }).catch(() => {});
  }, [initialUrl]);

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
      // Cloud API returns {"services": {...}}, facility returns {"facility_id": "..."}.
      const body = await response.json();
      if (body.facility_id) {
        setTestResult("error");
        setTestError("This is a facility API (port 8100), not the cloud API. Enter the cloud API URL instead.");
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

  return (
    <>
      <CardHeader>
        <CardTitle>Connect to API</CardTitle>
        <CardDescription>
          Enter the URL of your Teleop Manager API server. This is where
          your station will register and sync data.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label
            htmlFor="api-url"
            className="text-[12px] font-medium text-muted-foreground"
          >
            API URL
          </label>
          <Input
            id="api-url"
            type="url"
            placeholder="http://localhost:8000"
            value={apiUrl}
            onChange={(e) => {
              setApiUrl(e.target.value);
              setTestResult("idle");
              setTestError(null);
            }}
          />
        </div>

        {testResult === "success" && (
          <Alert variant="success">
            <AlertDescription>
              Connected to API successfully
            </AlertDescription>
          </Alert>
        )}

        {testResult === "error" && testError && (
          <Alert variant="error">
            <AlertDescription>
              {testError}
            </AlertDescription>
          </Alert>
        )}

        <div className="flex items-center gap-2 justify-end">
          <Button
            variant="outline"
            onClick={testConnection}
            disabled={testing || !apiUrl.trim()}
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
            onClick={() => onNext(apiUrl.replace(/\/+$/, ""))}
            disabled={testResult !== "success"}
          >
            Continue
            <ArrowRight className="size-3.5" />
          </Button>
        </div>
      </CardContent>
    </>
  );
}

// ---------------------------------------------------------------------------
// Step 2: Station Identity
// ---------------------------------------------------------------------------

function StepStationIdentity({
  apiUrl,
  onBack,
  onNext,
}: {
  apiUrl: string;
  onBack: () => void;
  onNext: () => void;
}) {
  const [stationName, setStationName] = useState("");
  const isLoading = useAuthStore((s) => s.isLoading);
  const error = useAuthStore((s) => s.error);
  const auth = useAuthStore((s) => s.auth);
  const generateIdentity = useAuthStore((s) => s.generateIdentity);
  const clearError = useAuthStore((s) => s.clearError);

  const isPending = auth.status === "pending";

  const handleGenerate = useCallback(async () => {
    clearError();
    await generateIdentity(apiUrl, stationName.trim());
  }, [apiUrl, stationName, generateIdentity, clearError]);

  // Show success + continue when identity is generated
  if (isPending) {
    return (
      <>
        <CardHeader>
          <CardTitle>Identity Generated</CardTitle>
          <CardDescription>
            Your station identity has been created and registered.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="rounded-lg border border-border bg-surface p-4 flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <Fingerprint className="size-4 text-highlight" />
              <span className="text-[13px] font-medium">
                {auth.station_name}
              </span>
            </div>
            <div className="text-[12px] text-muted-foreground font-mono">
              {auth.fingerprint.slice(0, 16)}...
            </div>
          </div>
          <Alert variant="success">
            <AlertDescription>
              Station registered successfully. Awaiting admin approval.
            </AlertDescription>
          </Alert>
          <div className="flex justify-end">
            <Button onClick={onNext}>
              Continue
              <ArrowRight className="size-3.5" />
            </Button>
          </div>
        </CardContent>
      </>
    );
  }

  return (
    <>
      <CardHeader>
        <CardTitle>Station Identity</CardTitle>
        <CardDescription>
          Give your station a name and generate a cryptographic identity.
          This creates a unique keypair and registers the station with the API.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <label
            htmlFor="station-name"
            className="text-[12px] font-medium text-muted-foreground"
          >
            Station Name
          </label>
          <Input
            id="station-name"
            type="text"
            placeholder="e.g., Lab Station 1"
            value={stationName}
            onChange={(e) => setStationName(e.target.value)}
            disabled={isLoading}
          />
        </div>

        {error && (
          <Alert variant="error">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        <div className="flex items-center gap-2 justify-between">
          <Button
            variant="ghost"
            onClick={onBack}
            disabled={isLoading}
          >
            <ArrowLeft className="size-3.5" />
            Back
          </Button>
          <Button
            onClick={handleGenerate}
            disabled={isLoading || !stationName.trim()}
          >
            {isLoading ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                Generating...
              </>
            ) : (
              <>
                <Fingerprint className="size-3.5" />
                Generate Identity
              </>
            )}
          </Button>
        </div>
      </CardContent>
    </>
  );
}

// ---------------------------------------------------------------------------
// Step 3: Storage Check
// ---------------------------------------------------------------------------

function StepStorageCheck({
  onBack,
  onComplete,
}: {
  onBack: () => void;
  onComplete: () => void;
}) {
  const [phase, setPhase] = useState<
    "checking" | "provisioning" | "idle" | "manual"
  >("checking");
  const [testResult, setTestResult] = useState<"idle" | "success" | "error">(
    "idle",
  );
  const [testMessage, setTestMessage] = useState<string | null>(null);

  // Manual entry fields
  const [endpoint, setEndpoint] = useState("");
  const [accessKey, setAccessKey] = useState("");
  const [secretKey, setSecretKey] = useState("");
  const [bucket, setBucket] = useState("");
  const [region, setRegion] = useState("auto");
  const [saving, setSaving] = useState(false);

  // Pre-fill from existing config (persisted or env vars) on mount
  const [configSource, setConfigSource] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;

    async function prefill() {
      try {
        const config = await commands.getStorageConfig();
        if (cancelled) return;
        setEndpoint(config.endpoint || "");
        setAccessKey(config.access_key || "");
        setSecretKey(config.secret_key_masked || "");
        setBucket(config.bucket || "");
        setRegion(config.region || "auto");
        setConfigSource(config.source);
      } catch {
        // No config available — leave fields empty
      }
      if (!cancelled) {
        setPhase("manual");
      }
    }

    prefill();
    return () => {
      cancelled = true;
    };
  }, []);

  const secretUnchanged = secretKey.includes("****") || secretKey === "";
  const handleSaveAndTest = useCallback(async () => {
    setSaving(true);
    setTestResult("idle");
    setTestMessage(null);
    try {
      if (secretUnchanged && configSource) {
        // Secret wasn't edited — test using the existing config (env or persisted)
        const result = await commands.testPersistedStorage();
        if (result.success) {
          // Config verified from env/persisted source
        }
        setTestResult(result.success ? "success" : "error");
        setTestMessage(result.message);
      } else {
        // User entered new credentials — test and save
        const result = await commands.testStorageConnection({
          endpoint,
          accessKey,
          secretKey,
          bucket,
          region,
        });
        if (result.success) {
          await commands.updateStorageConfig({
            endpoint,
            accessKey,
            secretKey,
            bucket,
            region,
          });
        }
        setTestResult(result.success ? "success" : "error");
        setTestMessage(result.message);
      }
    } catch (err) {
      setTestResult("error");
      setTestMessage(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }, [endpoint, accessKey, secretKey, bucket, region, secretUnchanged, configSource]);

  const isLoading = phase === "checking" || phase === "provisioning";

  return (
    <>
      <CardHeader>
        <CardTitle>Storage Check</CardTitle>
        <CardDescription>
          {isLoading
            ? "Verifying storage credentials..."
            : testResult === "success"
              ? "Storage is configured and ready for uploads."
              : "Verify that episode uploads will work before finishing setup."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {/* Connection status */}
        <div className="rounded-lg border border-border bg-surface p-3 flex items-center gap-3">
          {saving ? (
            <Loader2 className="size-5 animate-spin text-muted-foreground shrink-0" />
          ) : testResult === "success" ? (
            <div className="flex size-8 items-center justify-center rounded-full bg-emerald-500/10 shrink-0">
              <CheckCircle2 className="size-4 text-emerald-500" />
            </div>
          ) : testResult === "error" ? (
            <div className="flex size-8 items-center justify-center rounded-full bg-destructive/10 shrink-0">
              <XCircle className="size-4 text-destructive" />
            </div>
          ) : (
            <div className="flex size-8 items-center justify-center rounded-full bg-muted shrink-0">
              <CloudUpload className="size-4 text-muted-foreground" />
            </div>
          )}
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-medium">
              {saving ? "Testing connection..." : testResult === "success" ? "Storage connected" : testResult === "error" ? "Connection failed" : "Not tested"}
            </div>
            {testMessage && (
              <div className="text-[11px] text-muted-foreground truncate">
                {testMessage}
              </div>
            )}
          </div>
          {testResult !== "idle" && !saving && (
            <Button variant="ghost" size="sm" onClick={handleSaveAndTest} className="shrink-0">
              <Wifi className="size-3.5" />
              Retest
            </Button>
          )}
        </div>

        {/* Credential fields */}
        <div className="space-y-3">
          <div className="space-y-1.5">
            <label className="text-[12px] font-medium text-muted-foreground">
              S3-Compatible Endpoint
            </label>
            <Input
              placeholder="https://acct.r2.cloudflarestorage.com"
              value={endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
              disabled={saving}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-muted-foreground">
                Access Key
              </label>
              <Input
                placeholder="Access key"
                value={accessKey}
                onChange={(e) => setAccessKey(e.target.value)}
                disabled={saving}
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-muted-foreground">
                Secret Key
              </label>
              <Input
                type="password"
                placeholder="Secret key"
                value={secretKey}
                onChange={(e) => setSecretKey(e.target.value)}
                disabled={saving}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-muted-foreground">
                Bucket
              </label>
              <Input
                placeholder="teleop-data"
                value={bucket}
                onChange={(e) => setBucket(e.target.value)}
                disabled={saving}
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-muted-foreground">
                Region
              </label>
              <Input
                placeholder="auto"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                disabled={saving}
              />
            </div>
          </div>
        </div>

        {/* Test & Save button */}
        {testResult !== "success" && (
          <Button
            onClick={handleSaveAndTest}
            disabled={
              saving ||
              !endpoint.trim() ||
              !accessKey.trim() ||
              !secretKey.trim() ||
              !bucket.trim()
            }
          >
            {saving ? (
              <>
                <Loader2 className="size-3.5 animate-spin" /> Testing...
              </>
            ) : (
              <>
                <Wifi className="size-3.5" /> Test & Save
              </>
            )}
          </Button>
        )}

        {/* Navigation */}
        <div className="flex items-center justify-between">
          <Button variant="ghost" onClick={onBack}>
            <ArrowLeft className="size-3.5" />
            Back
          </Button>
          <div className="flex items-center gap-2">
            {testResult !== "success" && (
              <Button
                variant="ghost"
                size="sm"
                onClick={onComplete}
                className="text-muted-foreground"
              >
                Skip for now
              </Button>
            )}
            <Button
              onClick={onComplete}
              disabled={testResult !== "success"}
            >
              Finish Setup
              <ArrowRight className="size-3.5" />
            </Button>
          </div>
        </div>
      </CardContent>
    </>
  );
}

// ---------------------------------------------------------------------------
// Main wizard
// ---------------------------------------------------------------------------

export function SetupWizard({ onComplete }: { onComplete?: () => void }) {
  const [step, setStep] = useState(1);
  const [apiUrl, setApiUrl] = useState("");
  const auth = useAuthStore((s) => s.auth);

  // When auth transitions away from "unregistered" (identity generated),
  // advance to the storage step if not already there.
  const effectiveStep =
    auth.status !== "unregistered" && step < 3 ? 3 : step;

  return (
    <div className="flex items-center justify-center min-h-screen p-6">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <div className="flex justify-center mb-3">
            <VerletLogo className="size-12" />
          </div>
          <h1 className="font-serif text-2xl font-medium tracking-tight mb-1">
            Teleop Station
          </h1>
          <p className="text-[13px] text-muted-foreground">
            First-time setup
          </p>
        </div>

        <StepIndicator current={effectiveStep} />

        <Card>
          {effectiveStep === 1 && (
            <StepApiConnection
              initialUrl={apiUrl || undefined}
              onNext={(url) => {
                setApiUrl(url);
                setStep(2);
              }}
            />
          )}
          {effectiveStep === 2 && (
            <StepStationIdentity
              apiUrl={apiUrl}
              onBack={() => setStep(1)}
              onNext={() => setStep(3)}
            />
          )}
          {effectiveStep === 3 && (
            <StepStorageCheck
              onBack={() => setStep(2)}
              onComplete={() => onComplete?.()}
            />
          )}
        </Card>
      </div>
    </div>
  );
}
