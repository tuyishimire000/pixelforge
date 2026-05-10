import { useState } from "react";
import { useAuthStore } from "@/stores/auth-store";
import { Button } from "@/components/ui/button";

export function SetupWizard() {
  const [step, setStep] = useState<"api" | "register">("api");
  const [apiUrl, setApiUrl] = useState(
    () => localStorage.getItem("ego_api_url") || ""
  );
  const [stationName, setStationName] = useState("");
  const [testStatus, setTestStatus] = useState<"idle" | "testing" | "ok" | "error">("idle");
  const [testError, setTestError] = useState("");

  const register = useAuthStore((s) => s.register);
  const loading = useAuthStore((s) => s.loading);
  const error = useAuthStore((s) => s.error);

  const testConnection = async () => {
    setTestStatus("testing");
    setTestError("");
    try {
      const resp = await fetch(`${apiUrl.replace(/\/$/, "")}/health`);
      if (resp.ok) {
        setTestStatus("ok");
        localStorage.setItem("ego_api_url", apiUrl);
      } else {
        setTestStatus("error");
        setTestError(`Server returned ${resp.status}`);
      }
    } catch (e) {
      setTestStatus("error");
      setTestError(String(e));
    }
  };

  const handleRegister = async () => {
    await register(apiUrl.replace(/\/$/, ""), stationName);
  };

  return (
    <div className="flex h-screen items-center justify-center bg-background app-gradient">
      <div className="w-full max-w-md p-8 space-y-6">
        <div className="text-center space-y-2">
          <h1 className="text-2xl font-bold">Ego Recorder Setup</h1>
          <p className="text-sm text-muted-foreground">
            Register this device with the central API
          </p>
        </div>

        {step === "api" && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">API URL</label>
              <input
                type="text"
                value={apiUrl}
                onChange={(e) => {
                  setApiUrl(e.target.value);
                  setTestStatus("idle");
                }}
                placeholder="https://api.example.com"
                className="w-full px-3 py-2 rounded-md border bg-background text-sm"
              />
            </div>

            <div className="flex gap-2">
              <Button
                onClick={testConnection}
                disabled={!apiUrl || testStatus === "testing"}
                variant="outline"
                className="flex-1"
              >
                {testStatus === "testing" ? "Testing..." : "Test Connection"}
              </Button>
            </div>

            {testStatus === "ok" && (
              <p className="text-sm text-green-500">Connected successfully</p>
            )}
            {testStatus === "error" && (
              <p className="text-sm text-red-500">{testError}</p>
            )}

            <Button
              onClick={() => setStep("register")}
              disabled={testStatus !== "ok"}
              className="w-full"
            >
              Next
            </Button>
          </div>
        )}

        {step === "register" && (
          <div className="space-y-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">Device Name</label>
              <input
                type="text"
                value={stationName}
                onChange={(e) => setStationName(e.target.value)}
                placeholder="ego-recorder-01"
                className="w-full px-3 py-2 rounded-md border bg-background text-sm"
              />
              <p className="text-xs text-muted-foreground">
                A human-readable name to identify this device
              </p>
            </div>

            {error && (
              <p className="text-sm text-red-500">{error}</p>
            )}

            <div className="flex gap-2">
              <Button
                onClick={() => setStep("api")}
                variant="outline"
                className="flex-1"
              >
                Back
              </Button>
              <Button
                onClick={handleRegister}
                disabled={!stationName || loading}
                className="flex-1"
              >
                {loading ? "Registering..." : "Register"}
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
