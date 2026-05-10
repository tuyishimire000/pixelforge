# Phase 13: Control Mode Infrastructure - Context

**Gathered:** 2026-02-13
**Status:** Ready for planning

<domain>
## Phase Boundary

Control mux in control_node enabling teleop/policy mode switching, E-stop propagation to all action sources, action chunk player for 5Hz-to-60Hz expansion, and DummyVla adapter for testing. No mid-trial intervention — trials are fully autonomous (operator watches and grades). Leader arm tracking (mirroring follower) is deferred to DAgger phase.

</domain>

<decisions>
## Implementation Decisions

### Mode Switching UX
- Auto-switch on trial lifecycle: starting a trial switches to policy, ending/e-stopping switches back to teleop
- Manual toggle also available via UI button + keyboard shortcut for non-trial use
- Visual feedback: persistent mode badge in station header ("TELEOP" / "POLICY") plus brief color flash/banner on transition
- Instant switch — no confirmation dialog when entering policy mode
- Mode toggle button disabled (grayed out with tooltip) when no model is loaded
- Mode toggle locked to policy during an active trial — only E-stop and End Trial available

### E-stop & Safety Behavior
- E-stop in policy mode: freeze in place immediately, then relax servos after short delay (1-2s) so operator can manually reposition
- After E-stop release: always return to teleop mode — operator must explicitly re-enter policy mode
- E-stop during a trial: trial ends immediately with distinct `e_stopped` result (separate from success/failure/partial) for analytics differentiation
- Policy mode has configurable velocity/torque limits per model (in model config) as an extra safety layer beyond E-stop

### Trial Execution Model (No Intervention)
- Trials are fully autonomous — policy drives the follower, leader arm is idle/gravity-comp
- Operator's only actions during a trial: watch camera feeds, E-stop if dangerous, End Trial when done
- No mid-trial takeover or manual intervention in this phase
- Mid-trial intervention and DAgger deferred to a later phase
- Force threshold detection on leader arm deferred to DAgger phase (not needed when trials are hands-off)

### DummyVla Testing
- Visible in UI as a selectable test model with a "Test" badge — operators can select it and run trials like a real model
- Produces sinusoidal motion on all joints — predictable, visually verifiable
- Runs on CPU only, loads instantly — no GPU required, works on development laptops
- Amplitude is for simulation/testing purposes only, not necessarily safe for real hardware

### Claude's Discretion
- Exact keyboard shortcut for mode toggle
- Badge colors and flash animation timing
- Sinusoidal frequency and amplitude parameters for DummyVla
- Servo relax delay duration after E-stop
- Action chunk player interpolation details (hold-last vs other strategies)

</decisions>

<specifics>
## Specific Ideas

- "During eval we want the leader to match the follower position, so there's no mismatch on takeover" — deferred to DAgger phase, but this is the vision for future intervention support
- "There should be two modes, one with intervention and one without" — for now, only non-intervention (autonomous) mode. Intervention mode comes with DAgger
- Velocity/torque limits configurable per-model — different models may need different safety envelopes

</specifics>

<deferred>
## Deferred Ideas

- **Leader arm active tracking (mirroring follower)** — needed for DAgger intervention, not for autonomous eval trials
- **Force threshold detection for auto-takeover** — needed for DAgger, not for hands-off trials
- **Mid-trial intervention mode** — separate from pure eval; allows operator to take over and correct, logging interventions
- **DAgger workflow** — full intervention + data collection during policy execution, separate milestone

</deferred>

---

*Phase: 13-control-mode-infrastructure*
*Context gathered: 2026-02-13*
