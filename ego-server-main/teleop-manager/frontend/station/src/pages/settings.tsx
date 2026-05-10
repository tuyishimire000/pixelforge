/**
 * Settings page — hardware, server config, operator profile, about.
 */

import { useState, useEffect, useCallback } from "react";
import { useAuthStore } from "@/stores/authStore";
import { commands } from "@/lib/tauri";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn, errorMessage } from "@/lib/utils";
import {
  Server,
  User,
  Info,
  Wifi,
  WifiOff,
  Loader2,
  LogOut,
  RefreshCw,
  HardDrive,
  CheckCircle2,
  XCircle,
} from "lucide-react";
import type {
  ApiConnectivity,
  StorageConfigResponse,
  DiscoveredFacility,
  FacilityStatus,
} from "@/lib/tauri";

// ---------------------------------------------------------------------------
// Tab definitions
// ---------------------------------------------------------------------------

type SettingsTab = "server" | "storage" | "operator" | "about";

const TABS: {
  id: SettingsTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { id: "server", label: "Server", icon: Server },
  { id: "storage", label: "Storage", icon: HardDrive },
  { id: "operator", label: "Operator", icon: User },
  { id: "about", label: "About", icon: Info },
];

// ---------------------------------------------------------------------------
// Server config tab
// ---------------------------------------------------------------------------

function ServerTab() {
  const [apiUrl, setApiUrl] = useState("");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<"idle" | "success" | "error">("idle");
  const [testError, setTestError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [connectivity, setConnectivity] = useState<ApiConnectivity | null>(null);

  useEffect(() => {
    // Show the actual persisted API URL (from identity config), not just the env var.
    // Falls back to env var if no identity exists yet.
    commands.getConfiguredApiUrl().then((url) => { if (url) setApiUrl(url); }).catch(() => {});
    commands.getConnectivity().then(setConnectivity).catch(() => {});
  }, []);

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
        setTestError("This is a facility API, not the cloud API. Use the Storage tab to configure facility connections.");
        return;
      }
      setTestResult("success");
    } catch (err) {
      setTestResult("error");
      setTestError(err instanceof Error ? err.message : "Connection failed");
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
    <div className="p-6 max-w-2xl space-y-6">
      <div>
        <h2 className="font-serif text-lg font-medium tracking-tight">
          Server Configuration
        </h2>
        <p className="text-sm text-muted-foreground mt-1">
          Configure the API server this station connects to.
        </p>
      </div>

      {/* Connection status */}
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-2">
        <div className="flex items-center gap-2">
          {connectivity?.online ? (
            <Wifi className="size-4 text-emerald-500" />
          ) : (
            <WifiOff className="size-4 text-destructive" />
          )}
          <span className="text-sm font-medium">
            {connectivity?.online ? "Connected" : "Disconnected"}
          </span>
        </div>
        {connectivity && !connectivity.online && connectivity.consecutive_failures > 0 && (
          <p className="text-xs text-muted-foreground">
            {connectivity.consecutive_failures} consecutive failures
          </p>
        )}
        {connectivity?.last_success_at && (
          <p className="text-xs text-muted-foreground">
            Last connected: {new Date(connectivity.last_success_at).toLocaleString()}
          </p>
        )}
      </div>

      {/* API URL */}
      <div className="space-y-3">
        <div className="space-y-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">
            API URL
          </label>
          <Input
            type="url"
            placeholder="http://10.0.1.5:8000"
            value={apiUrl}
            onChange={(e) => {
              setApiUrl(e.target.value);
              setTestResult("idle");
              setSaved(false);
            }}
            disabled={saving}
          />
        </div>

        {testResult === "success" && !saved && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
            <Wifi className="size-3.5" /> Connected successfully
          </p>
        )}
        {testResult === "error" && testError && (
          <p className="text-xs text-destructive flex items-center gap-1.5">
            <WifiOff className="size-3.5" /> {testError}
          </p>
        )}
        {saved && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400">
            Server URL updated. Restart the app to connect.
          </p>
        )}

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={testConnection}
            disabled={testing || saving || !apiUrl.trim()}
          >
            {testing ? (
              <><Loader2 className="size-3.5 animate-spin" /> Testing...</>
            ) : (
              "Test Connection"
            )}
          </Button>
          <Button
            size="sm"
            onClick={handleSave}
            disabled={testResult !== "success" || saving || saved}
          >
            {saving ? <><Loader2 className="size-3.5 animate-spin" /> Saving...</> : saved ? "Saved" : "Save"}
          </Button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Storage config tab
// ---------------------------------------------------------------------------

function StorageTab() {
  const [config, setConfig] = useState<StorageConfigResponse | null>(null);
  const [endpoint, setEndpoint] = useState("");
  const [accessKey, setAccessKey] = useState("");
  const [secretKey, setSecretKey] = useState("");
  const [bucket, setBucket] = useState("");
  const [region, setRegion] = useState("auto");
  const [apiUrl, setApiUrl] = useState("");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<"idle" | "success" | "error">("idle");
  const [testMessage, setTestMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  // Facility auto-provisioning state
  const [facilityStatus, setFacilityStatus] = useState<FacilityStatus | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [discoveredFacilities, setDiscoveredFacilities] = useState<DiscoveredFacility[]>([]);
  const [enrolling, setEnrolling] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [enrollToken, setEnrollToken] = useState("");
  const [facilityUrl, setFacilityUrl] = useState("");
  const [enrollStationName, setEnrollStationName] = useState("");
  const [enrollStationType, setEnrollStationType] = useState("single_arm");
  const [facilityError, setFacilityError] = useState<string | null>(null);
  const [facilitySuccess, setFacilitySuccess] = useState<string | null>(null);

  // Pull station name from auth state for enrollment default
  const auth = useAuthStore((s) => s.auth);
  const hasIdentity = auth.status !== "unregistered";

  useEffect(() => {
    commands.getStorageConfig().then((cfg) => {
      setConfig(cfg);
      setEndpoint(cfg.endpoint);
      setAccessKey(cfg.access_key);
      setBucket(cfg.bucket);
      setRegion(cfg.region);
      if (cfg.api_url) setApiUrl(cfg.api_url);
      // Don't pre-fill secret — user must re-enter to save
    }).catch(() => {});
    commands.getFacilityStatus().then(setFacilityStatus).catch(() => {});
  }, []);

  // Default station name from auth state (station_name is set during identity generation)
  useEffect(() => {
    if (!enrollStationName && auth.status !== "unregistered") {
      setEnrollStationName((auth as { station_name: string }).station_name);
    }
  }, [auth, enrollStationName]);

  const resetFeedback = () => {
    setTestResult("idle");
    setTestMessage(null);
    setSaved(false);
  };

  const testConnection = useCallback(async () => {
    if (!secretKey.trim()) {
      setTestResult("error");
      setTestMessage("Secret key is required to test the connection");
      return;
    }
    setTesting(true);
    resetFeedback();
    try {
      const result = await commands.testStorageConnection({
        endpoint: endpoint.replace(/\/+$/, ""),
        accessKey,
        secretKey,
        bucket,
        region,
      });
      setTestResult(result.success ? "success" : "error");
      setTestMessage(result.message);
    } catch (err) {
      setTestResult("error");
      setTestMessage(errorMessage(err));
    } finally {
      setTesting(false);
    }
  }, [endpoint, accessKey, secretKey, bucket, region]);

  const handleSave = useCallback(async () => {
    setSaving(true);
    try {
      await commands.updateStorageConfig({
        endpoint: endpoint.replace(/\/+$/, ""),
        accessKey,
        secretKey,
        bucket,
        region,
        apiUrl: apiUrl.trim() || undefined,
      });
      setSaved(true);
      // Refresh config display
      commands.getStorageConfig().then(setConfig).catch(() => {});
    } catch (err) {
      setTestResult("error");
      setTestMessage(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }, [endpoint, accessKey, secretKey, bucket, region, apiUrl]);

  const allFieldsFilled = endpoint.trim() && accessKey.trim() && secretKey.trim() && bucket.trim() && region.trim();

  return (
    <div className="p-6 max-w-2xl space-y-6">
      <div>
        <h2 className="font-serif text-lg font-medium tracking-tight">
          Storage Configuration
        </h2>
        <p className="text-sm text-muted-foreground mt-1">
          Configure cloud storage credentials for episode uploads. Stations upload
          directly to R2 by default. For facility LAN setups, you can configure a
          local MinIO endpoint instead.
        </p>
      </div>

      {/* Connection status card */}
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-2">
        <div className="flex items-center gap-2">
          {config ? (
            <>
              <HardDrive className="size-4 text-muted-foreground" />
              <span className="text-sm font-medium">
                {config.source === "persisted" ? "Configured" : "Using defaults"}
              </span>
            </>
          ) : (
            <>
              <HardDrive className="size-4 text-muted-foreground/40" />
              <span className="text-sm text-muted-foreground">Loading...</span>
            </>
          )}
        </div>
        {config && (
          <>
            <p className="text-xs text-muted-foreground">
              Endpoint: {config.endpoint}
            </p>
            <p className="text-xs text-muted-foreground">
              Bucket: {config.bucket}
            </p>
            <p className="text-xs text-muted-foreground">
              Source: {config.source === "persisted" ? "Saved config" : "Environment variables"}
            </p>
          </>
        )}
      </div>

      {/* Facility auto-provisioning */}
      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-3">
        <h3 className="text-sm font-medium">Auto-Provisioning</h3>
        {facilityStatus?.enrolled ? (
          <div className="space-y-2">
            <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
              <CheckCircle2 className="size-3.5" />
              Enrolled with {facilityStatus.facility_name}
            </p>
            <p className="text-xs text-muted-foreground">
              Station ID: {facilityStatus.station_id}
            </p>
            {facilityStatus.credential_expires_at && (
              <p className="text-xs text-muted-foreground">
                Credentials expire: {new Date(facilityStatus.credential_expires_at).toLocaleDateString()}
              </p>
            )}
            <div className="flex items-center gap-2 mt-2">
              <Button
                variant="outline"
                size="sm"
                onClick={async () => {
                  setRefreshing(true);
                  setFacilityError(null);
                  setFacilitySuccess(null);
                  try {
                    await commands.refreshCredentials();
                    setFacilitySuccess("Credentials refreshed successfully");
                    commands.getStorageConfig().then(setConfig).catch(() => {});
                    commands.getFacilityStatus().then(setFacilityStatus).catch(() => {});
                  } catch (err) {
                    setFacilityError(errorMessage(err));
                  } finally {
                    setRefreshing(false);
                  }
                }}
                disabled={refreshing}
              >
                {refreshing ? (
                  <><Loader2 className="size-3.5 animate-spin" /> Refreshing...</>
                ) : (
                  <><RefreshCw className="size-3.5" /> Refresh Credentials</>
                )}
              </Button>
              <Button
                variant="outline"
                size="sm"
                className="text-destructive hover:text-destructive"
                onClick={async () => {
                  setFacilityError(null);
                  setFacilitySuccess(null);
                  try {
                    await commands.clearFacilityConfig();
                    setFacilityStatus(null);
                    setFacilitySuccess("Facility disconnected. You can now enroll with a different facility or enter credentials manually below.");
                    // Refresh storage config display
                    commands.getStorageConfig().then((cfg) => {
                      setConfig(cfg);
                      setEndpoint(cfg.endpoint);
                      setAccessKey(cfg.access_key);
                      setBucket(cfg.bucket);
                      setRegion(cfg.region);
                    }).catch(() => setConfig(null));
                  } catch (err) {
                    setFacilityError(errorMessage(err));
                  }
                }}
              >
                Disconnect Facility
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {!hasIdentity ? (
              <p className="text-xs text-amber-600 dark:text-amber-400">
                Complete the Server setup first to generate a station identity before enrolling with a facility.
              </p>
            ) : (
              <>
                <p className="text-xs text-muted-foreground">
                  Discover a facility on the LAN to automatically provision R2 storage credentials.
                </p>

                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={async () => {
                      setDiscovering(true);
                      setFacilityError(null);
                      setDiscoveredFacilities([]);
                      try {
                        const found = await commands.discoverFacility();
                        // Dedup by facility_id (mDNS can return duplicates)
                        const seen = new Set<string>();
                        const unique = found.filter((f) => {
                          if (seen.has(f.facility_id)) return false;
                          seen.add(f.facility_id);
                          return true;
                        });
                        setDiscoveredFacilities(unique);
                        if (unique.length === 1) {
                          setFacilityUrl(unique[0].api_url);
                        }
                        if (unique.length === 0) {
                          setFacilityError("No facilities found on the network. Enter the URL manually.");
                        }
                      } catch (err) {
                        setFacilityError(errorMessage(err));
                      } finally {
                        setDiscovering(false);
                      }
                    }}
                    disabled={discovering || enrolling}
                  >
                    {discovering ? (
                      <><Loader2 className="size-3.5 animate-spin" /> Searching...</>
                    ) : (
                      <><Wifi className="size-3.5" /> Discover Facility</>
                    )}
                  </Button>
                </div>

                {discoveredFacilities.length > 0 && (
                  <div className="space-y-1">
                    {discoveredFacilities.map((f) => (
                      <button
                        key={f.facility_id}
                        type="button"
                        className={cn(
                          "w-full text-left rounded-md border p-2 text-xs transition-colors",
                          facilityUrl === f.api_url
                            ? "border-primary bg-primary/5"
                            : "border-border hover:border-primary/50",
                        )}
                        onClick={() => setFacilityUrl(f.api_url)}
                      >
                        <span className="font-medium">{f.facility_name}</span>
                        <span className="text-muted-foreground ml-2">{f.api_url}</span>
                      </button>
                    ))}
                  </div>
                )}

                <div className="space-y-1.5">
                  <label className="text-[12px] font-medium text-muted-foreground">
                    Facility URL
                  </label>
                  <Input
                    placeholder="http://10.0.1.5:8100"
                    value={facilityUrl}
                    onChange={(e) => { setFacilityUrl(e.target.value); setFacilityError(null); }}
                    disabled={enrolling}
                  />
                </div>

                <div className="space-y-1.5">
                  <label className="text-[12px] font-medium text-muted-foreground">
                    Enrollment Token
                  </label>
                  <Input
                    placeholder="fac-enroll-..."
                    value={enrollToken}
                    onChange={(e) => { setEnrollToken(e.target.value); setFacilityError(null); }}
                    disabled={enrolling}
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label className="text-[12px] font-medium text-muted-foreground">
                      Station Name
                    </label>
                    <Input
                      placeholder="e.g. Station-A"
                      value={enrollStationName}
                      onChange={(e) => setEnrollStationName(e.target.value)}
                      disabled={enrolling}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[12px] font-medium text-muted-foreground">
                      Station Type
                    </label>
                    <Input
                      placeholder="single_arm"
                      value={enrollStationType}
                      onChange={(e) => setEnrollStationType(e.target.value)}
                      disabled={enrolling}
                    />
                  </div>
                </div>

                <Button
                  size="sm"
                  onClick={async () => {
                    setEnrolling(true);
                    setFacilityError(null);
                    setFacilitySuccess(null);
                    try {
                      const result = await commands.enrollStation({
                        apiUrl: facilityUrl.replace(/\/+$/, ""),
                        enrollmentToken: enrollToken,
                        stationName: enrollStationName.trim() || "Station",
                        stationType: enrollStationType.trim() || "single_arm",
                      });
                      setFacilitySuccess(
                        `Enrolled with ${result.facility_name}! Credentials saved automatically.`,
                      );
                      // Clear enrollment form
                      setEnrollToken("");
                      setFacilityUrl("");
                      setDiscoveredFacilities([]);
                      // Refresh all config state
                      commands.getStorageConfig().then((cfg) => {
                        setConfig(cfg);
                        setEndpoint(cfg.endpoint);
                        setAccessKey(cfg.access_key);
                        setBucket(cfg.bucket);
                        setRegion(cfg.region);
                      }).catch(() => {});
                      commands.getFacilityStatus().then(setFacilityStatus).catch(() => {});
                    } catch (err) {
                      setFacilityError(errorMessage(err));
                    } finally {
                      setEnrolling(false);
                    }
                  }}
                  disabled={enrolling || !facilityUrl.trim() || !enrollToken.trim() || !enrollStationName.trim()}
                >
                  {enrolling ? (
                    <><Loader2 className="size-3.5 animate-spin" /> Enrolling...</>
                  ) : (
                    "Enroll Station"
                  )}
                </Button>
              </>
            )}
          </div>
        )}

        {facilityError && (
          <p className="text-xs text-destructive flex items-center gap-1.5">
            <XCircle className="size-3.5" /> {facilityError}
          </p>
        )}
        {facilitySuccess && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
            <CheckCircle2 className="size-3.5" /> {facilitySuccess}
          </p>
        )}
      </div>

      {/* Credential inputs */}
      <div className="space-y-3">
        <div className="space-y-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">
            S3-Compatible Endpoint
          </label>
          <Input
            type="url"
            placeholder="https://[account-id].r2.cloudflarestorage.com"
            value={endpoint}
            onChange={(e) => { setEndpoint(e.target.value); resetFeedback(); }}
            disabled={saving}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label className="text-[12px] font-medium text-muted-foreground">
              Access Key
            </label>
            <Input
              placeholder="access-key-id"
              value={accessKey}
              onChange={(e) => { setAccessKey(e.target.value); resetFeedback(); }}
              disabled={saving}
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-[12px] font-medium text-muted-foreground">
              Secret Key
            </label>
            <Input
              type="password"
              placeholder="Enter secret key"
              value={secretKey}
              onChange={(e) => { setSecretKey(e.target.value); resetFeedback(); }}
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
              placeholder="robotics-datasets"
              value={bucket}
              onChange={(e) => { setBucket(e.target.value); resetFeedback(); }}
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
              onChange={(e) => { setRegion(e.target.value); resetFeedback(); }}
              disabled={saving}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">
            Facility API URL <span className="font-normal text-muted-foreground/60">(optional, for reference only)</span>
          </label>
          <Input
            type="url"
            placeholder="http://10.0.1.5:8100"
            value={apiUrl}
            onChange={(e) => { setApiUrl(e.target.value); resetFeedback(); }}
            disabled={saving}
          />
        </div>

        {/* Test/save feedback */}
        {testResult === "success" && !saved && testMessage && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
            <CheckCircle2 className="size-3.5" /> {testMessage}
          </p>
        )}
        {testResult === "error" && testMessage && (
          <p className="text-xs text-destructive flex items-center gap-1.5">
            <XCircle className="size-3.5" /> {testMessage}
          </p>
        )}
        {saved && (
          <p className="text-xs text-emerald-600 dark:text-emerald-400">
            Storage configuration saved. Uploads will use the new credentials immediately.
          </p>
        )}

        {/* Action buttons */}
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={testConnection}
            disabled={testing || saving || !allFieldsFilled}
          >
            {testing ? (
              <><Loader2 className="size-3.5 animate-spin" /> Testing...</>
            ) : (
              "Test Connection"
            )}
          </Button>
          <Button
            size="sm"
            onClick={handleSave}
            disabled={testResult !== "success" || saving || saved}
          >
            {saving ? <><Loader2 className="size-3.5 animate-spin" /> Saving...</> : saved ? "Saved" : "Save"}
          </Button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Operator tab
// ---------------------------------------------------------------------------

function OperatorTab() {
  const auth = useAuthStore((s) => s.auth);
  const logout = useAuthStore((s) => s.logout);
  const switchOperator = useAuthStore((s) => s.switchOperator);
  const cachedOperators = useAuthStore((s) => s.cachedOperators);
  const loadCachedOperators = useAuthStore((s) => s.loadCachedOperators);

  useEffect(() => {
    loadCachedOperators();
  }, [loadCachedOperators]);

  const isActive = auth.status === "active";

  return (
    <div className="p-6 max-w-2xl space-y-6">
      <div>
        <h2 className="font-serif text-lg font-medium tracking-tight">
          Operator Profile
        </h2>
        <p className="text-sm text-muted-foreground mt-1">
          Current operator session and account management.
        </p>
      </div>

      {isActive && auth.status === "active" && (
        <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-4 space-y-3">
          <div className="flex items-center gap-3">
            <div className="flex items-center justify-center w-10 h-10 rounded-full bg-primary/10 text-primary font-semibold text-lg">
              {auth.operator_name.charAt(0).toUpperCase()}
            </div>
            <div>
              <p className="text-sm font-medium">{auth.operator_name}</p>
              <p className="text-xs text-muted-foreground">{auth.operator_email}</p>
            </div>
          </div>

          <div className="flex items-center gap-2 pt-2 border-t border-border">
            <Button variant="outline" size="sm" onClick={switchOperator}>
              <RefreshCw className="size-3.5" />
              Switch Operator
            </Button>
            <Button variant="outline" size="sm" onClick={logout} className="text-destructive hover:text-destructive">
              <LogOut className="size-3.5" />
              Log Out
            </Button>
          </div>
        </div>
      )}

      {!isActive && (
        <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border p-6 text-center">
          <User className="size-8 text-muted-foreground/30 mx-auto mb-2" />
          <p className="text-sm text-muted-foreground">No operator logged in</p>
        </div>
      )}

      {/* Cached operators */}
      {cachedOperators.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
            Recent Operators
          </h3>
          <div className="space-y-1">
            {cachedOperators.map((op) => (
              <div
                key={op.operator_id}
                className="flex items-center justify-between rounded-lg border border-border px-3 py-2 text-sm"
              >
                <div>
                  <p className="font-medium">{op.operator_name}</p>
                  <p className="text-xs text-muted-foreground">{op.operator_email}</p>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {new Date(op.last_used_at).toLocaleDateString()}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// About tab
// ---------------------------------------------------------------------------

function AboutTab() {
  const auth = useAuthStore((s) => s.auth);
  const stationId = auth.status !== "unregistered" ? auth.station_id : null;
  const stationName = auth.status !== "unregistered" ? auth.station_name : null;
  const fingerprint = auth.status !== "unregistered" ? auth.fingerprint : null;

  return (
    <div className="p-6 max-w-2xl space-y-6">
      <div>
        <h2 className="font-serif text-lg font-medium tracking-tight">
          About
        </h2>
        <p className="text-sm text-muted-foreground mt-1">
          Station identity and version information.
        </p>
      </div>

      <div className="backdrop-blur-[var(--glass-blur)] bg-card rounded-lg border border-border divide-y divide-border">
        {stationName && (
          <div className="flex items-center justify-between px-4 py-3">
            <span className="text-xs text-muted-foreground">Station Name</span>
            <span className="text-sm font-medium">{stationName}</span>
          </div>
        )}
        {stationId && (
          <div className="flex items-center justify-between px-4 py-3">
            <span className="text-xs text-muted-foreground">Station ID</span>
            <span className="text-xs font-mono text-muted-foreground">{stationId}</span>
          </div>
        )}
        {fingerprint && (
          <div className="flex items-center justify-between px-4 py-3">
            <span className="text-xs text-muted-foreground">Fingerprint</span>
            <span className="text-xs font-mono text-muted-foreground truncate max-w-[200px]">
              {fingerprint}
            </span>
          </div>
        )}
        <div className="flex items-center justify-between px-4 py-3">
          <span className="text-xs text-muted-foreground">Auth Status</span>
          <span className="text-xs font-medium capitalize">{auth.status}</span>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Settings page
// ---------------------------------------------------------------------------

export function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("server");

  return (
    <div className="flex h-full">
      {/* Tab sidebar */}
      <aside className="w-48 flex-shrink-0 border-r border-border p-3 space-y-1">
        {TABS.map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                "w-full flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors text-left",
                activeTab === tab.id
                  ? "bg-accent text-foreground font-medium"
                  : "text-muted-foreground hover:text-foreground hover:bg-accent/50",
              )}
            >
              <Icon className="size-4" />
              {tab.label}
            </button>
          );
        })}
      </aside>

      {/* Tab content */}
      <div className="flex-1 min-w-0 overflow-y-auto">
        {activeTab === "server" && <ServerTab />}
        {activeTab === "storage" && <StorageTab />}
        {activeTab === "operator" && <OperatorTab />}
        {activeTab === "about" && <AboutTab />}
      </div>
    </div>
  );
}
