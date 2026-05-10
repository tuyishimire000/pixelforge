/**
 * Root-level auth gate that conditionally renders the app shell based on
 * the four-state auth machine:
 *
 *   unregistered -> SetupWizard
 *   pending      -> PendingApprovalScreen (auto-polls, redirects on approval)
 *   registered   -> LoginScreen (with OperatorPicker for cached operators)
 *   active       -> children (dashboard)
 *
 * Auth state is hydrated on mount before any UI renders, preventing
 * flash of wrong content.
 *
 * Multi-operator support (Phase 5):
 *   OperatorPicker shows cached operator cards above the login form.
 *   Tapping a card triggers silent token refresh -- instant login if valid,
 *   password fallback if expired.
 *
 * Hardware readiness is enforced at the recording level (Start Episode
 * button gated by HardwareChecklist in TaskDetailPanel), not at the
 * auth gate level.
 */

import { useEffect, useRef, useState, useCallback, type FormEvent } from "react";
import { useAuthStore } from "@/stores/authStore";
import { VerletLogo } from "@/components/verlet-logo";
import type { AuthStateSnapshot, CachedOperator } from "@/stores/authStore";
import { commands } from "@/lib/tauri";
import type { DiscoveredFacility, FacilityStatus } from "@/lib/tauri";
import { SetupWizard } from "@/components/setup-wizard";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ChangeServerDialog } from "@/components/change-server-dialog";
import { cn, errorMessage } from "@/lib/utils";
import { Loader2, Clock, Fingerprint, RefreshCw, User, X, Server, Wifi, CheckCircle2, XCircle, HardDrive } from "lucide-react";

// ---------------------------------------------------------------------------
// Loading screen (shown during auth hydration)
// ---------------------------------------------------------------------------

function LoadingScreen() {
  return (
    <div className="flex items-center justify-center min-h-screen">
      <div className="flex flex-col items-center gap-3">
        <Loader2 className="size-6 animate-spin text-muted-foreground" />
        <p className="text-[13px] text-muted-foreground">
          Initializing station...
        </p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// PendingApprovalScreen (full-page, auto-polls, redirects on approval)
// ---------------------------------------------------------------------------

/**
 * Full-page screen shown when station is registered but awaiting admin
 * approval. Auto-polls every 5 seconds. Once approved, the auth store
 * transitions to "registered" and the AuthGate renders LoginScreen.
 *
 * Also allows the operator to set up the facility connection while waiting,
 * so storage is ready by the time approval comes through.
 */
function PendingApprovalScreen({
  auth,
}: {
  auth: Extract<AuthStateSnapshot, { status: "pending" }>;
}) {
  const error = useAuthStore((s) => s.error);
  const checkApproval = useAuthStore((s) => s.checkApproval);
  const [checking, setChecking] = useState(false);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Facility setup state
  const [facilityStatus, setFacilityStatus] = useState<FacilityStatus | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [discoveredFacilities, setDiscoveredFacilities] = useState<DiscoveredFacility[]>([]);
  const [enrolling, setEnrolling] = useState(false);
  const [enrollToken, setEnrollToken] = useState("");
  const [facilityUrl, setFacilityUrl] = useState("");
  const [enrollStationName, setEnrollStationName] = useState(auth.station_name);
  const [enrollStationType, setEnrollStationType] = useState("single_arm");
  const [facilityError, setFacilityError] = useState<string | null>(null);
  const [facilitySuccess, setFacilitySuccess] = useState<string | null>(null);
  // Storage test state (post-enrollment verification)
  const [testingStorage, setTestingStorage] = useState(false);
  const [storageTestResult, setStorageTestResult] = useState<"idle" | "success" | "error">("idle");
  const [storageTestMessage, setStorageTestMessage] = useState<string | null>(null);

  // Auto-poll approval every 5 seconds
  useEffect(() => {
    intervalRef.current = setInterval(() => {
      checkApproval();
    }, 5000);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [checkApproval]);

  // Load facility status on mount
  useEffect(() => {
    commands.getFacilityStatus().then(setFacilityStatus).catch(() => {});
  }, []);

  const handleManualCheck = async () => {
    setChecking(true);
    try {
      await checkApproval();
    } finally {
      setChecking(false);
    }
  };

  const handleDiscover = useCallback(async () => {
    setDiscovering(true);
    setFacilityError(null);
    setDiscoveredFacilities([]);
    try {
      const found = await commands.discoverFacility();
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
  }, []);

  const handleEnroll = useCallback(async () => {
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
      setEnrollToken("");
      setFacilityUrl("");
      setDiscoveredFacilities([]);
      commands.getFacilityStatus().then(setFacilityStatus).catch(() => {});
    } catch (err) {
      setFacilityError(errorMessage(err));
    } finally {
      setEnrolling(false);
    }
  }, [facilityUrl, enrollToken, enrollStationName, enrollStationType]);

  const handleTestStorage = useCallback(async () => {
    setTestingStorage(true);
    setStorageTestResult("idle");
    setStorageTestMessage(null);
    try {
      const result = await commands.testPersistedStorage();
      setStorageTestResult(result.success ? "success" : "error");
      setStorageTestMessage(result.message);
    } catch (err) {
      setStorageTestResult("error");
      setStorageTestMessage(errorMessage(err));
    } finally {
      setTestingStorage(false);
    }
  }, []);

  const isEnrolled = facilityStatus?.enrolled === true;

  return (
    <div className="flex items-center justify-center min-h-screen p-6">
      <div className="w-full max-w-md space-y-4">
        <div className="text-center mb-6">
          <div className="flex justify-center mb-3">
            <VerletLogo className="size-12" />
          </div>
          <h1 className="font-serif text-2xl font-medium tracking-tight mb-1">
            Teleop Station
          </h1>
          <p className="text-[13px] text-muted-foreground">
            Station setup
          </p>
        </div>

        {/* Approval status card */}
        <Card className="backdrop-blur-[var(--glass-blur)]">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-3">
              <div className="flex size-10 items-center justify-center rounded-full bg-warning/10 shrink-0">
                <Clock className="size-5 text-warning" />
              </div>
              <div>
                <CardTitle className="text-base">Pending Approval</CardTitle>
                <CardDescription className="text-[12px]">
                  Waiting for an admin to approve this station.
                </CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div className="rounded-lg border border-border bg-surface p-3 flex items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-full bg-highlight/10 shrink-0">
                <Fingerprint className="size-4 text-highlight" />
              </div>
              <div className="min-w-0">
                <div className="text-[13px] font-serif font-medium truncate">
                  {auth.station_name}
                </div>
                <div className="text-[11px] text-muted-foreground font-mono truncate">
                  {auth.fingerprint.slice(0, 16)}...
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-[12px] text-muted-foreground">
                <Loader2 className="size-3 animate-spin" />
                <span>Checking automatically...</span>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-[11px]"
                onClick={handleManualCheck}
                disabled={checking}
              >
                {checking ? (
                  <Loader2 className="size-3 animate-spin" />
                ) : (
                  <RefreshCw className="size-3" />
                )}
                Check Now
              </Button>
            </div>

            {error && (
              <Alert variant="error">
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
          </CardContent>
        </Card>

        {/* Facility connection card */}
        <Card className="backdrop-blur-[var(--glass-blur)]">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-3">
              <div className={cn(
                "flex size-10 items-center justify-center rounded-full shrink-0",
                isEnrolled ? "bg-emerald-500/10" : "bg-muted",
              )}>
                {isEnrolled ? (
                  <CheckCircle2 className="size-5 text-emerald-500" />
                ) : (
                  <HardDrive className="size-5 text-muted-foreground" />
                )}
              </div>
              <div>
                <CardTitle className="text-base">Facility Connection</CardTitle>
                <CardDescription className="text-[12px]">
                  {isEnrolled
                    ? `Connected to ${facilityStatus.facility_name}`
                    : "Connect to a facility to configure storage."}
                </CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {isEnrolled ? (
              <>
                {/* Enrolled status */}
                <div className="rounded-lg border border-border bg-surface p-3 space-y-1.5">
                  <p className="text-[12px] text-muted-foreground">
                    Station ID: <span className="font-mono">{facilityStatus.station_id}</span>
                  </p>
                  {facilityStatus.credential_expires_at && (
                    <p className="text-[12px] text-muted-foreground">
                      Credentials expire: {new Date(facilityStatus.credential_expires_at).toLocaleDateString()}
                    </p>
                  )}
                </div>

                {/* Test storage connection */}
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full"
                  onClick={handleTestStorage}
                  disabled={testingStorage}
                >
                  {testingStorage ? (
                    <><Loader2 className="size-3.5 animate-spin" /> Testing storage...</>
                  ) : (
                    <><Wifi className="size-3.5" /> Test Storage Connection</>
                  )}
                </Button>

                {storageTestResult === "success" && storageTestMessage && (
                  <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
                    <CheckCircle2 className="size-3.5 shrink-0" /> {storageTestMessage}
                  </p>
                )}
                {storageTestResult === "error" && storageTestMessage && (
                  <p className="text-xs text-destructive flex items-center gap-1.5">
                    <XCircle className="size-3.5 shrink-0" /> {storageTestMessage}
                  </p>
                )}

                {facilitySuccess && (
                  <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
                    <CheckCircle2 className="size-3.5 shrink-0" /> {facilitySuccess}
                  </p>
                )}
              </>
            ) : (
              <>
                {/* Discovery */}
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full"
                  onClick={handleDiscover}
                  disabled={discovering || enrolling}
                >
                  {discovering ? (
                    <><Loader2 className="size-3.5 animate-spin" /> Searching...</>
                  ) : (
                    <><Wifi className="size-3.5" /> Discover Facility</>
                  )}
                </Button>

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

                {/* Enrollment form */}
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
                  className="w-full"
                  onClick={handleEnroll}
                  disabled={enrolling || !facilityUrl.trim() || !enrollToken.trim() || !enrollStationName.trim()}
                >
                  {enrolling ? (
                    <><Loader2 className="size-3.5 animate-spin" /> Enrolling...</>
                  ) : (
                    "Enroll Station"
                  )}
                </Button>

                {facilityError && (
                  <p className="text-xs text-destructive flex items-center gap-1.5">
                    <XCircle className="size-3.5 shrink-0" /> {facilityError}
                  </p>
                )}
                {facilitySuccess && (
                  <p className="text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
                    <CheckCircle2 className="size-3.5 shrink-0" /> {facilitySuccess}
                  </p>
                )}
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// OperatorPicker (cached operator cards for fast switching)
// ---------------------------------------------------------------------------

/**
 * Horizontal list of cached operator cards shown above the login form.
 * Tapping a card triggers switchToOperator (silent token refresh).
 * X button removes the operator from the cache.
 */
function OperatorPicker({
  operators,
  switchingTo,
  onSelect,
  onRemove,
}: {
  operators: CachedOperator[];
  switchingTo: string | null;
  onSelect: (operatorId: string) => void;
  onRemove: (operatorId: string) => void;
}) {
  if (operators.length === 0) return null;

  return (
    <div className="space-y-2">
      <p className="text-[12px] font-medium text-muted-foreground">
        Recent operators
      </p>
      <div className="flex flex-wrap gap-2">
        {operators.map((op) => {
          const isSwitching = switchingTo === op.operator_id;
          return (
            <button
              key={op.operator_id}
              type="button"
              className="relative flex items-center gap-2.5 rounded-lg border border-border
                         bg-surface px-3 py-2.5 hover:bg-surface/80 transition-colors
                         text-left group min-w-0 flex-1 basis-[calc(50%-0.25rem)] max-w-full
                         disabled:opacity-60 disabled:cursor-wait"
              onClick={() => onSelect(op.operator_id)}
              disabled={switchingTo !== null}
            >
              <div className="flex size-8 items-center justify-center rounded-full
                              bg-highlight/10 shrink-0">
                {isSwitching ? (
                  <Loader2 className="size-4 text-highlight animate-spin" />
                ) : (
                  <User className="size-4 text-highlight" />
                )}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-serif font-medium truncate">
                  {op.operator_name}
                </div>
                <div className="text-[11px] text-muted-foreground truncate">
                  {op.operator_email}
                </div>
              </div>
              <button
                type="button"
                className="opacity-0 group-hover:opacity-100 transition-opacity p-1
                           rounded hover:bg-destructive/10 shrink-0"
                onClick={(e) => {
                  e.stopPropagation();
                  onRemove(op.operator_id);
                }}
                aria-label={`Remove ${op.operator_name}`}
              >
                <X className="size-3.5 text-muted-foreground" />
              </button>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// LoginScreen (with operator picker for cached operators)
// ---------------------------------------------------------------------------

function LoginScreen({
  auth,
}: {
  auth: Extract<AuthStateSnapshot, { status: "registered" }>;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const isLoading = useAuthStore((s) => s.isLoading);
  const error = useAuthStore((s) => s.error);
  const login = useAuthStore((s) => s.login);
  const clearError = useAuthStore((s) => s.clearError);
  const [serverDialogOpen, setServerDialogOpen] = useState(false);

  // Multi-operator state
  const cachedOperators = useAuthStore((s) => s.cachedOperators);
  const switchError = useAuthStore((s) => s.switchError);
  const switchingTo = useAuthStore((s) => s.switchingTo);
  const expiredEmail = useAuthStore((s) => s.expiredEmail);
  const loadCachedOperators = useAuthStore((s) => s.loadCachedOperators);
  const switchToOperator = useAuthStore((s) => s.switchToOperator);
  const removeCachedOperator = useAuthStore((s) => s.removeCachedOperator);

  // Load cached operators on mount
  useEffect(() => {
    loadCachedOperators();
  }, [loadCachedOperators]);

  // Pre-fill email when a switch attempt failed due to expired session.
  // The expiredEmail is set by the auth store before switchingTo is cleared,
  // so it reliably carries the target operator's email.
  useEffect(() => {
    if (expiredEmail) {
      setEmail(expiredEmail);
      setPassword("");
    }
  }, [expiredEmail]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) return;
    clearError();
    login(email.trim(), password);
  };

  // Clear error when user starts typing (reduces friction)
  const handleEmailChange = (value: string) => {
    setEmail(value);
    if (error) clearError();
  };
  const handlePasswordChange = (value: string) => {
    setPassword(value);
    if (error) clearError();
  };

  const hasCachedOperators = cachedOperators.length > 0;

  return (
    <div className="flex items-center justify-center min-h-screen p-6">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <div className="flex justify-center mb-3">
            <VerletLogo className="size-12" />
          </div>
          <h1 className="font-serif text-2xl font-medium tracking-tight mb-1">
            Teleop Station
          </h1>
          <p className="text-[13px] text-muted-foreground">
            Operator sign in
          </p>
        </div>

        {/* Cached operator picker */}
        {hasCachedOperators && (
          <div className="mb-4">
            <OperatorPicker
              operators={cachedOperators}
              switchingTo={switchingTo}
              onSelect={switchToOperator}
              onRemove={removeCachedOperator}
            />

            {/* Switch error alert (recording in progress, session expired, etc.) */}
            {switchError && (
              <Alert variant="error" className="mt-3">
                <AlertDescription>{switchError}</AlertDescription>
              </Alert>
            )}

            {/* Divider between picker and manual login */}
            <div className="relative my-5">
              <div className="absolute inset-0 flex items-center">
                <div className="w-full border-t border-border" />
              </div>
              <div className="relative flex justify-center text-[11px]">
                <span className="bg-background px-3 text-muted-foreground">
                  or sign in with a different account
                </span>
              </div>
            </div>
          </div>
        )}

        <Card className="backdrop-blur-[var(--glass-blur)]">
          <CardHeader>
            <CardTitle>Sign In</CardTitle>
            <CardDescription>
              Sign in to start recording episodes.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {/* Station identity -- prominent display for multi-station labs */}
            <div className="rounded-lg border border-border bg-surface p-3 flex items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-full bg-highlight/10 shrink-0">
                <Fingerprint className="size-4 text-highlight" />
              </div>
              <div className="min-w-0">
                <div className="text-[13px] font-serif font-medium truncate">
                  {auth.station_name}
                </div>
                <div className="text-[11px] text-muted-foreground font-mono truncate">
                  {auth.fingerprint.slice(0, 16)}...
                </div>
              </div>
            </div>

            <form onSubmit={handleSubmit} className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <label
                  htmlFor="login-email"
                  className="text-[12px] font-medium text-muted-foreground"
                >
                  Email
                </label>
                <Input
                  id="login-email"
                  type="email"
                  placeholder="operator@example.com"
                  value={email}
                  onChange={(e) => handleEmailChange(e.target.value)}
                  disabled={isLoading}
                  autoComplete="email"
                  autoFocus={!hasCachedOperators}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <label
                  htmlFor="login-password"
                  className="text-[12px] font-medium text-muted-foreground"
                >
                  Password
                </label>
                <Input
                  id="login-password"
                  type="password"
                  placeholder="Password"
                  value={password}
                  onChange={(e) => handlePasswordChange(e.target.value)}
                  disabled={isLoading}
                  autoComplete="current-password"
                />
              </div>

              {error && (
                <Alert variant="error">
                  <AlertDescription>{error}</AlertDescription>
                </Alert>
              )}

              <Button
                type="submit"
                disabled={isLoading || !email.trim() || !password}
                className="w-full"
              >
                {isLoading ? (
                  <>
                    <Loader2 className="size-3.5 animate-spin" />
                    Signing in...
                  </>
                ) : (
                  "Sign In"
                )}
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="mt-3 text-center">
          <button
            type="button"
            className="inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground transition-colors"
            onClick={() => setServerDialogOpen(true)}
          >
            <Server className="size-3" />
            Change server
          </button>
        </div>

        <ChangeServerDialog
          open={serverDialogOpen}
          onOpenChange={setServerDialogOpen}
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// AuthGate
// ---------------------------------------------------------------------------

export function AuthGate({ children }: { children: React.ReactNode }) {
  const auth = useAuthStore((s) => s.auth);
  const initialized = useAuthStore((s) => s.initialized);
  const initialize = useAuthStore((s) => s.initialize);

  // Track whether the setup wizard flow has been completed this session.
  // When auth starts as "unregistered" the wizard is in progress; it stays
  // active through the "pending" transition so the facility step can run
  // after identity generation. On app restart (auth already "pending") the
  // wizard is considered done and PendingApprovalScreen shows instead.
  const [wizardDone, setWizardDone] = useState(true);

  // Initialize auth on mount -- hydrate state from Rust backend
  useEffect(() => {
    if (!initialized) {
      initialize();
    }
  }, [initialized, initialize]);

  // When auth initializes as unregistered, mark wizard as in-progress
  useEffect(() => {
    if (auth.status === "unregistered") {
      setWizardDone(false);
    }
  }, [auth.status]);

  // Show loading while auth state is hydrating
  if (!initialized) {
    return <LoadingScreen />;
  }

  switch (auth.status) {
    case "unregistered":
      return <SetupWizard onComplete={() => setWizardDone(true)} />;
    case "pending":
      // Keep showing wizard during pending if the user just came from
      // step 2 (identity generation) and hasn't finished the facility step.
      if (!wizardDone) {
        return <SetupWizard onComplete={() => setWizardDone(true)} />;
      }
      return <PendingApprovalScreen auth={auth} />;
    case "registered":
      return <LoginScreen auth={auth} />;
    case "active":
      return <>{children}</>;
  }
}
