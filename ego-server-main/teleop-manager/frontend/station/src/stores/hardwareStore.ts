/**
 * Zustand store for hardware discovery & setup state.
 *
 * Manages the hardware profile (CAN interfaces, cameras, assignments),
 * scan/enable/assign/settings actions that delegate to Tauri commands,
 * and UI loading flags.
 *
 * The profile is persisted on the Rust side (hardware/config.json) and
 * loaded on mount. All mutations go through Tauri commands which update
 * the persisted profile, then we reload it to stay in sync.
 */

import { create } from "zustand";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  HardwareProfile,
  CameraSettings,
  CanDiagnostics,
  SuggestedCameraRole,
} from "@/lib/tauri";
import { commands } from "@/lib/tauri";
import { errorMessage } from "@/lib/utils";
import { toast } from "sonner";

// Re-export for components that only need the type
export type { HardwareProfile, CameraSettings };

// ---------------------------------------------------------------------------
// Setup wizard step type
// ---------------------------------------------------------------------------

export type SetupWizardStep =
  | "idle"
  | "scanning"           // scan + enable CAN + diagnose
  | "trigger_prompt"     // waiting for user to squeeze leader trigger (bimanual only)
  | "trigger_listening"  // actively listening for trigger squeeze
  | "gripper_prompt"     // waiting for user to squeeze follower gripper (bimanual only)
  | "gripper_listening"  // actively listening for gripper squeeze
  | "camera_labeling"    // showing camera label UI
  | "complete"
  | "error";

// ---------------------------------------------------------------------------
// Store interface
// ---------------------------------------------------------------------------

interface HardwareState {
  profile: HardwareProfile | null;
  scanning: boolean;
  error: string | null;
  enablingCan: string | "batch" | null; // interface name currently being enabled, or "batch" for batch mode
  canError: Record<string, string>; // per-interface error messages
  batchEnableResults: [string, string | null][] | null; // per-interface results from batch enable (auto-clears after 5s)
  installingUdev: boolean;
  udevInstalled: boolean;
  syncing: boolean;

  // Hotplug state
  hotplugWarnings: Record<string, string>; // role -> warning message
  hasUnsavedChanges: boolean; // set true when config changes after initial setup

  // CAN diagnostics state
  diagnosingCan: Record<string, boolean>; // interfaces currently being diagnosed
  canDiagnostics: Record<string, CanDiagnostics>; // interface name -> diagnostics

  // Setup wizard state
  setupWizardStep: SetupWizardStep;
  setupWizardError: string | null;
  setupLeaderInterfaces: string[];
  setupFollowerInterfaces: string[];
  suggestedCameraRoles: SuggestedCameraRole[];
  setupWizardDiagnostics: [string, CanDiagnostics][];

  // Actions
  loadProfile: () => Promise<void>;
  scan: () => Promise<void>;
  quickSetup: () => Promise<void>;
  checkHardwareUnchanged: () => Promise<boolean>;
  enableCan: (name: string, bitrate: number) => Promise<void>;
  enableCanBatch: () => Promise<void>;
  validateCameraAssignments: () => Promise<string[]>;
  assignCamera: (role: string, deviceId: string) => Promise<void>;
  unassignCamera: (role: string) => Promise<void>;
  setCameraAssignment: (deviceId: string, role: string | null) => Promise<void>;
  saveCameraSettings: (deviceId: string, settings: CameraSettings) => Promise<void>;
  installUdevRules: () => Promise<void>;
  syncToApi: () => Promise<void>;
  confirmArmType: () => Promise<void>;
  setArmPlatform: (platform: string) => Promise<void>;
  clearError: () => void;
  completeSetup: () => Promise<void>;

  // CAN diagnostics
  diagnoseCan: (name: string) => Promise<void>;

  // USB reset
  resettingUsb: boolean;
  resetCanUsb: () => Promise<void>;

  // Setup wizard
  runSetupWizard: () => Promise<void>;
  listenForTriggerSqueeze: (interfaceName: string) => Promise<boolean>;
  identifyLeaders: (leaderInterfaces: string[]) => Promise<string | null>;
  identifyFollowers: (followerInterfaces: string[]) => Promise<string | null>;
  confirmCameraLabels: () => Promise<void>;
  resetSetupWizard: () => void;

  // Hotplug
  initHotplugListener: () => () => void;
  markUnsavedChanges: () => void;

  // Global hardware monitor
  startMonitor: () => void;
  stopMonitor: () => void;
}

// ---------------------------------------------------------------------------
// Setup completion computation
// ---------------------------------------------------------------------------

/**
 * Compute whether the hardware setup is complete given the current profile
 * and the required camera roles (from task or defaults).
 *
 * Conditions:
 * 1. CAN: at least one CAN interface is "up", OR zero CAN interfaces (camera-only station)
 * 2. Arm type: arm_type_confirmed, OR only 1 CAN (auto-confirmed single_arm),
 *    OR zero CAN interfaces (no arms needed)
 * 3. If requiredRoles provided: all required roles have camera assignments
 *    whose device_id still maps to a connected camera
 * 4. If no requiredRoles: at least one camera assigned to any role
 */
export function computeSetupComplete(
  profile: HardwareProfile,
  requiredRoles: string[],
): boolean {
  const canInterfaces = profile.can_interfaces ?? [];
  const assignments = profile.camera_assignments ?? {};
  const cameras = profile.cameras ?? [];

  // Build set of connected camera device_ids (those that passed grab test)
  const connectedDeviceIds = new Set(
    cameras.filter((c) => c.grab_test_passed).map((c) => c.device_id),
  );

  // 1. CAN check: at least one UP, or zero CAN (camera-only)
  const canSatisfied =
    canInterfaces.length === 0 ||
    canInterfaces.some((iface) => iface.state === "up");

  // 2. Arm type check
  const armSatisfied =
    canInterfaces.length === 0 ||
    profile.arm_type_confirmed ||
    canInterfaces.length <= 2; // single_arm (1 pair) auto-confirmed

  // 3/4. Camera role check — verify assigned device is still connected
  let cameraSatisfied: boolean;
  if (requiredRoles.length > 0) {
    cameraSatisfied = requiredRoles.every(
      (role) => !!assignments[role] && connectedDeviceIds.has(assignments[role]),
    );
  } else {
    cameraSatisfied = Object.values(assignments).some((deviceId) =>
      connectedDeviceIds.has(deviceId),
    );
  }

  return canSatisfied && armSatisfied && cameraSatisfied;
}


// ---------------------------------------------------------------------------
// Convenience selectors
// ---------------------------------------------------------------------------

export const selectSetupComplete = (s: HardwareState) =>
  s.profile?.setup_complete ?? false;

export const selectInferredRobotType = (s: HardwareState) =>
  s.profile?.inferred_robot_type ?? null;

// ---------------------------------------------------------------------------
// Module-scoped monitor state (not in Zustand to avoid re-renders)
// ---------------------------------------------------------------------------

let monitorIntervalId: number | null = null;
let monitorHotplugCleanup: (() => void) | null = null;

/** Shallow comparison of hardware-relevant fields to avoid unnecessary re-renders. */
function profileChanged(a: HardwareProfile, b: HardwareProfile): boolean {
  // CAN interface count or states changed
  if (a.can_interfaces.length !== b.can_interfaces.length) return true;
  for (let i = 0; i < a.can_interfaces.length; i++) {
    if (
      a.can_interfaces[i].name !== b.can_interfaces[i].name ||
      a.can_interfaces[i].state !== b.can_interfaces[i].state ||
      a.can_interfaces[i].bitrate !== b.can_interfaces[i].bitrate
    ) {
      return true;
    }
  }

  // Camera count or device path existence changed
  if (a.cameras.length !== b.cameras.length) return true;
  for (let i = 0; i < a.cameras.length; i++) {
    if (
      a.cameras[i].device_path !== b.cameras[i].device_path ||
      a.cameras[i].grab_test_passed !== b.cameras[i].grab_test_passed
    ) {
      return true;
    }
  }

  return false;
}

// ---------------------------------------------------------------------------
// Store
// ---------------------------------------------------------------------------

export const useHardwareStore = create<HardwareState>((set, get) => ({
  // -- Defaults --
  profile: null,
  scanning: false,
  error: null,
  enablingCan: null,
  canError: {},
  batchEnableResults: null,
  installingUdev: false,
  udevInstalled: false,
  syncing: false,
  hotplugWarnings: {},
  hasUnsavedChanges: false,
  diagnosingCan: {},
  canDiagnostics: {},
  resettingUsb: false,
  setupWizardStep: "idle",
  setupWizardError: null,
  setupLeaderInterfaces: [],
  setupFollowerInterfaces: [],
  suggestedCameraRoles: [],
  setupWizardDiagnostics: [],

  // -- Actions --

  loadProfile: async () => {
    try {
      const profile = await commands.getHardwareProfile();
      set({ profile, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  scan: async () => {
    set({ scanning: true, error: null });
    try {
      const profile = await commands.scanHardware();
      set({ profile, scanning: false });
    } catch (err) {
      set({ scanning: false, error: errorMessage(err) });
    }
  },

  quickSetup: async () => {
    set({ scanning: true, error: null });
    try {
      const profile = await commands.quickSetup();
      set({ profile, scanning: false });
    } catch (err) {
      set({ scanning: false, error: errorMessage(err) });
    }
  },

  checkHardwareUnchanged: async () => {
    try {
      return await commands.checkHardwareUnchanged();
    } catch {
      return false;
    }
  },

  enableCan: async (name: string, bitrate: number) => {
    set((s) => {
      const { [name]: _, ...remainingErrors } = s.canError;
      return { enablingCan: name, canError: remainingErrors };
    });
    try {
      await commands.enableCanInterface(name, bitrate);
      // Lightweight refresh — picks up new CAN state without stopping camera previews
      const profile = await commands.refreshHardwareState();
      set({ profile, enablingCan: null });
    } catch (err) {
      set((s) => ({
        enablingCan: null,
        canError: { ...s.canError, [name]: errorMessage(err) },
      }));
    }
  },

  enableCanBatch: async () => {
    const { profile } = get();
    if (!profile) return;
    const downInterfaces = profile.can_interfaces
      .filter((i) => i.state !== "up")
      .map((i) => i.name);
    if (downInterfaces.length === 0) return;

    set({ enablingCan: "batch", batchEnableResults: null });
    try {
      const results = await commands.enableCanBatch(downInterfaces, 1000000);
      // Lightweight refresh — picks up new CAN states without stopping camera previews
      const freshProfile = await commands.refreshHardwareState();
      set({ profile: freshProfile, enablingCan: null, batchEnableResults: results });
      // Auto-clear results after 5s
      setTimeout(() => {
        set({ batchEnableResults: null });
      }, 5000);
    } catch (err) {
      set({ enablingCan: null, batchEnableResults: null, error: errorMessage(err) });
    }
  },

  validateCameraAssignments: async () => {
    try {
      return await commands.validateCameraAssignments();
    } catch {
      return [];
    }
  },

  assignCamera: async (role: string, deviceId: string) => {
    try {
      await commands.assignCameraRole(role, deviceId);
      const profile = await commands.getHardwareProfile();
      set({ profile, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  unassignCamera: async (role: string) => {
    try {
      await commands.unassignCameraRole(role);
      const profile = await commands.getHardwareProfile();
      set({ profile, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  setCameraAssignment: async (deviceId: string, role: string | null) => {
    try {
      await commands.setCameraAssignment(deviceId, role ?? undefined);
      const profile = await commands.getHardwareProfile();
      set({ profile, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  saveCameraSettings: async (deviceId: string, settings: CameraSettings) => {
    try {
      await commands.saveCameraSettings(deviceId, settings);
      const profile = await commands.getHardwareProfile();
      set({ profile, error: null });
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  installUdevRules: async () => {
    set({ installingUdev: true, error: null });
    try {
      await commands.installUdevRules();
      set({ installingUdev: false, udevInstalled: true });
    } catch (err) {
      set({ installingUdev: false, error: errorMessage(err) });
    }
  },

  syncToApi: async () => {
    set({ syncing: true, error: null });
    try {
      await commands.syncHardwareToApi();
      set({ syncing: false });
    } catch (err) {
      set({ syncing: false, error: errorMessage(err) });
    }
  },

  confirmArmType: async () => {
    const { profile } = get();
    if (!profile) return;
    // Optimistic update
    set({ profile: { ...profile, arm_type_confirmed: true } });
    try {
      await commands.confirmArmType();
    } catch (err) {
      // Revert on failure
      set({ profile: { ...profile, arm_type_confirmed: false }, error: errorMessage(err) });
    }
  },

  setArmPlatform: async (platform: string) => {
    try {
      await commands.setArmPlatform(platform);
      await commands.getHardwareProfile().then((p) => set({ profile: p }));
    } catch (err) {
      set({ error: errorMessage(err) });
    }
  },

  clearError: () => {
    set({ error: null });
  },

  completeSetup: async () => {
    const { profile } = get();
    if (!profile) return;

    // Stop all camera previews FIRST to release V4L2 devices.
    // Dora camera nodes need exclusive access to the devices.
    try {
      await commands.stopAllCameraPreviews();
    } catch {
      // Best-effort: don't block setup completion
    }

    // Persist setup_complete to disk via Rust, then update local state
    set({ syncing: true, error: null });
    try {
      await commands.markSetupComplete();
      set({ profile: { ...profile, setup_complete: true } });
    } catch (err) {
      set({ syncing: false, error: errorMessage(err) });
      return;
    }

    // Sync to API (best-effort — disk persistence is the important part)
    try {
      await commands.syncHardwareToApi();
    } catch (err) {
      // Don't fail the whole flow if API sync fails — setup is saved locally
      console.warn("API sync failed after setup complete:", err);
    }
    set({ syncing: false, hasUnsavedChanges: false });
  },

  // -- CAN diagnostics --

  diagnoseCan: async (name: string) => {
    set((s) => ({ diagnosingCan: { ...s.diagnosingCan, [name]: true } }));
    try {
      const diagnostics = await commands.diagnoseCanInterface(name);
      set((s) => {
        const { [name]: _, ...rest } = s.diagnosingCan;
        return {
          diagnosingCan: rest,
          canDiagnostics: { ...s.canDiagnostics, [name]: diagnostics },
        };
      });
      // Reload profile to pick up any role changes from the probe
      const profile = await commands.getHardwareProfile();
      set({ profile });
    } catch (err) {
      set((s) => {
        const { [name]: _, ...rest } = s.diagnosingCan;
        return { diagnosingCan: rest, error: errorMessage(err) };
      });
    }
  },

  // -- USB reset --

  resetCanUsb: async () => {
    set({ resettingUsb: true, error: null });
    try {
      const profile = await commands.resetCanUsb();
      set({ profile, resettingUsb: false });
      toast.info(`USB reset complete — found ${profile.can_interfaces.length} CAN interface(s)`);
    } catch (err) {
      set({ resettingUsb: false, error: errorMessage(err) });
    }
  },

  // -- Setup wizard --

  runSetupWizard: async () => {
    set({
      setupWizardStep: "scanning",
      setupWizardError: null,
      setupLeaderInterfaces: [],
      setupFollowerInterfaces: [],
      suggestedCameraRoles: [],
      setupWizardDiagnostics: [],
    });
    try {
      const result = await commands.runSetupWizard();
      // Update profile from wizard result
      set({ profile: result.profile, setupWizardDiagnostics: result.diagnostics });

      // Update canDiagnostics from the wizard diagnostics
      const diagnosticsMap: Record<string, typeof result.diagnostics[0][1]> = {};
      for (const [iface, diag] of result.diagnostics) {
        diagnosticsMap[iface] = diag;
      }
      set((s) => ({ canDiagnostics: { ...s.canDiagnostics, ...diagnosticsMap } }));

      // Auto-assign suggested camera roles ONLY when no assignments exist yet.
      // Existing assignments are persisted and must not be overwritten — the
      // scan order of /dev/videoN is non-deterministic across reboots, so
      // index-based suggestions would silently swap cameras.
      const hasExistingAssignments = Object.keys(result.profile.camera_assignments).length > 0;
      if (!hasExistingAssignments) {
        for (const suggestion of result.suggested_camera_roles) {
          if (suggestion.device_id) {
            try {
              await commands.assignCameraRole(suggestion.role, suggestion.device_id);
            } catch {
              // Best-effort: user can fix in the camera labeling step
            }
          }
        }
        // Reload profile after auto-assignments
        const updatedProfile = await commands.getHardwareProfile();
        set({ profile: updatedProfile });
      }

      if (result.needs_trigger) {
        // Bimanual: need user to squeeze LEFT trigger first
        set({
          setupWizardStep: "trigger_prompt",
          setupLeaderInterfaces: result.leader_interfaces,
          setupFollowerInterfaces: result.follower_interfaces,
          suggestedCameraRoles: result.suggested_camera_roles,
        });
      } else if (result.needs_gripper) {
        // Leaders already assigned but followers need identification
        set({
          setupWizardStep: "gripper_prompt",
          setupFollowerInterfaces: result.follower_interfaces,
          suggestedCameraRoles: result.suggested_camera_roles,
        });
      } else {
        // Single arm or auto-detected — go to camera labeling
        set({
          setupWizardStep: "camera_labeling",
          suggestedCameraRoles: result.suggested_camera_roles,
        });
      }
    } catch (err) {
      set({
        setupWizardStep: "error",
        setupWizardError: errorMessage(err),
      });
    }
  },

  listenForTriggerSqueeze: async (interfaceName: string) => {
    set({ setupWizardStep: "trigger_listening" });
    try {
      const squeezed = await commands.listenTriggerSqueeze(interfaceName, 30);
      if (squeezed) {
        // Reload profile to get updated roles
        const profile = await commands.getHardwareProfile();
        set({ profile });
        return true;
      }
      return false;
    } catch (err) {
      set({
        setupWizardStep: "error",
        setupWizardError: errorMessage(err),
      });
      return false;
    }
  },

  identifyLeaders: async (leaderInterfaces: string[]) => {
    set({ setupWizardStep: "trigger_listening" });
    try {
      const leftLeader = await commands.identifyBimanualLeaders(leaderInterfaces, 30);
      if (leftLeader) {
        // Reload profile to get updated roles
        const profile = await commands.getHardwareProfile();
        set({ profile });
        // Check if followers also need identification
        const { setupFollowerInterfaces } = get();
        if (setupFollowerInterfaces.length >= 2) {
          set({ setupWizardStep: "gripper_prompt" });
        } else {
          set({ setupWizardStep: "camera_labeling" });
        }
        return leftLeader;
      }
      // Timeout
      set({
        setupWizardStep: "error",
        setupWizardError: "No trigger squeeze detected within timeout. Try again.",
      });
      return null;
    } catch (err) {
      set({
        setupWizardStep: "error",
        setupWizardError: errorMessage(err),
      });
      return null;
    }
  },

  identifyFollowers: async (followerInterfaces: string[]) => {
    set({ setupWizardStep: "gripper_listening" });
    try {
      const leftFollower = await commands.identifyBimanualFollowers(followerInterfaces, 30);
      if (leftFollower) {
        // Reload profile to get updated roles (now has arm_identifications)
        const profile = await commands.getHardwareProfile();
        set({ profile, setupWizardStep: "camera_labeling" });
        return leftFollower;
      }
      // Timeout
      set({
        setupWizardStep: "error",
        setupWizardError: "No gripper squeeze detected within timeout. Try again.",
      });
      return null;
    } catch (err) {
      set({
        setupWizardStep: "error",
        setupWizardError: errorMessage(err),
      });
      return null;
    }
  },

  confirmCameraLabels: async () => {
    // Camera labels are assigned via assignCamera — just complete the wizard
    set({ setupWizardStep: "complete" });
    // Reload profile and complete setup
    try {
      const profile = await commands.getHardwareProfile();
      set({ profile });
      toast.success("Hardware setup wizard complete");
    } catch {
      // Best-effort
    }
  },

  resetSetupWizard: () => {
    set({
      setupWizardStep: "idle",
      setupWizardError: null,
      setupLeaderInterfaces: [],
      setupFollowerInterfaces: [],
      suggestedCameraRoles: [],
      setupWizardDiagnostics: [],
    });
  },

  // -- Hotplug --

  initHotplugListener: () => {
    let connectUnlisten: UnlistenFn | null = null;
    let disconnectUnlisten: UnlistenFn | null = null;
    let canConnectUnlisten: UnlistenFn | null = null;
    let canDisconnectUnlisten: UnlistenFn | null = null;
    let cancelled = false;
    let canRescanTimer: ReturnType<typeof setTimeout> | null = null;

    // Lightweight CAN refresh — picks up new CAN states and re-infers robot type
    // without stopping camera previews (unlike a full scan)
    const debouncedCanRefresh = () => {
      if (canRescanTimer) clearTimeout(canRescanTimer);
      canRescanTimer = setTimeout(() => {
        commands.refreshHardwareState().then((updatedProfile) => {
          set({ profile: updatedProfile });
        }).catch((err) => {
          console.error("CAN refresh failed:", err);
        });
      }, 1000);
    };

    // Helper: clear hotplug warnings for cameras that are back in the profile
    const clearResolvedWarnings = (profile: HardwareProfile) => {
      const { hotplugWarnings } = useHardwareStore.getState();
      const cameraDeviceIds = new Set(
        profile.cameras
          .filter((c) => c.grab_test_passed)
          .map((c) => c.device_id),
      );
      const updatedWarnings = { ...hotplugWarnings };
      let changed = false;
      for (const role of Object.keys(updatedWarnings)) {
        const assignedId = profile.camera_assignments[role];
        if (assignedId && cameraDeviceIds.has(assignedId)) {
          delete updatedWarnings[role];
          changed = true;
        }
      }
      if (changed) {
        useHardwareStore.setState({ hotplugWarnings: updatedWarnings });
      }
    };

    // Listen for camera connected — targeted single-camera scan (no preview stops)
    listen<{ device: string }>("hardware:camera-connected", (event) => {
      if (cancelled) return;
      const { profile } = useHardwareStore.getState();

      // Check if this camera was assigned to a role
      let roleMessage: string | null = null;
      if (profile) {
        const reconnectedCamera = profile.cameras.find(
          (c) => c.device_path === event.payload.device,
        );
        if (reconnectedCamera) {
          const assignments = profile.camera_assignments;
          for (const [role, deviceId] of Object.entries(assignments)) {
            if (deviceId === reconnectedCamera.device_id) {
              roleMessage = role;
              break;
            }
          }
        }
      }

      if (roleMessage) {
        toast.info(`Camera reconnected for ${roleMessage}: ${event.payload.device}`);
      } else {
        toast.info(`Camera connected: ${event.payload.device}`);
      }

      // Targeted scan — only probes this camera's USB port, other previews unaffected
      commands.scanSingleCamera(event.payload.device).then((updatedProfile) => {
        set({ profile: updatedProfile });
        clearResolvedWarnings(updatedProfile);
      }).catch((err) => {
        console.error("scanSingleCamera failed, falling back to full scan:", err);
        useHardwareStore.getState().scan();
      });
    }).then((fn) => {
      if (cancelled) fn();
      else connectUnlisten = fn;
    });

    // Listen for camera disconnected — lightweight refresh (no preview stops)
    listen<{ device: string }>("hardware:camera-disconnected", (event) => {
      if (cancelled) return;
      const { profile } = useHardwareStore.getState();
      toast.warning(`Camera disconnected: ${event.payload.device}`);

      // Check if the disconnected camera was assigned to a role
      if (profile) {
        const disconnectedDevice = event.payload.device;
        const assignments = profile.camera_assignments;
        const cameras = profile.cameras;
        // Find which camera has this device_path
        const disconnectedCamera = cameras.find(
          (c) => c.device_path === disconnectedDevice,
        );
        if (disconnectedCamera) {
          const warnings: Record<string, string> = {};
          for (const [role, deviceId] of Object.entries(assignments)) {
            if (deviceId === disconnectedCamera.device_id) {
              warnings[role] = `Camera for ${role} was disconnected`;
              toast.warning(
                `Camera for ${role} was disconnected`,
              );
            }
          }
          if (Object.keys(warnings).length > 0) {
            useHardwareStore.setState((s) => ({
              hotplugWarnings: { ...s.hotplugWarnings, ...warnings },
            }));
          }
        }
      }

      // Lightweight refresh marks disconnected camera's grab_test_passed = false
      // without stopping any other previews
      commands.refreshHardwareState().then((updatedProfile) => {
        set({ profile: updatedProfile });
      }).catch((err) => {
        console.error("refreshHardwareState failed:", err);
      });

      // Clean up the dead preview thread entry (thread self-terminates on device removal)
      commands.stopCameraPreview(event.payload.device).catch(() => {
        // Ignore — preview may already be gone
      });
    }).then((fn) => {
      if (cancelled) fn();
      else disconnectUnlisten = fn;
    });

    // Listen for CAN interface connected (full rescan needed for robot type inference)
    listen<{ interface: string }>("hardware:can-connected", (event) => {
      if (cancelled) return;
      toast.info(`CAN interface connected: ${event.payload.interface}`);
      debouncedCanRefresh();
    }).then((fn) => {
      if (cancelled) fn();
      else canConnectUnlisten = fn;
    });

    // Listen for CAN interface disconnected (full rescan needed for robot type inference)
    listen<{ interface: string }>("hardware:can-disconnected", (event) => {
      if (cancelled) return;
      toast.warning(`CAN interface disconnected: ${event.payload.interface}`);
      // Clear stale diagnostics for this interface
      useHardwareStore.setState((s) => {
        const { [event.payload.interface]: _, ...rest } = s.canDiagnostics;
        return { canDiagnostics: rest };
      });
      debouncedCanRefresh();
    }).then((fn) => {
      if (cancelled) fn();
      else canDisconnectUnlisten = fn;
    });

    // Return cleanup function
    return () => {
      cancelled = true;
      if (canRescanTimer) clearTimeout(canRescanTimer);
      connectUnlisten?.();
      disconnectUnlisten?.();
      canConnectUnlisten?.();
      canDisconnectUnlisten?.();
    };
  },

  markUnsavedChanges: () => {
    set({ hasUnsavedChanges: true });
  },

  // -- Global hardware monitor --

  startMonitor: () => {
    if (monitorIntervalId !== null) return; // already running

    // Clean up any orphaned hotplug listener from a partial stopMonitor
    if (monitorHotplugCleanup) {
      monitorHotplugCleanup();
      monitorHotplugCleanup = null;
    }

    // Start hotplug listener
    monitorHotplugCleanup = useHardwareStore.getState().initHotplugListener();

    // Poll refresh_hardware_state every 5 seconds
    const tick = async () => {
      try {
        const freshProfile = await commands.refreshHardwareState();
        const current = useHardwareStore.getState().profile;
        // Only update store if something actually changed (avoid unnecessary re-renders)
        if (!current || profileChanged(current, freshProfile)) {
          set({ profile: freshProfile });
        }
      } catch {
        // Best-effort: don't spam errors for a background poll
      }
    };

    // Run first tick immediately, then every 5s
    tick();
    monitorIntervalId = window.setInterval(tick, 5000);
  },

  stopMonitor: () => {
    if (monitorIntervalId !== null) {
      clearInterval(monitorIntervalId);
      monitorIntervalId = null;
    }
    if (monitorHotplugCleanup) {
      monitorHotplugCleanup();
      monitorHotplugCleanup = null;
    }
  },
}));
