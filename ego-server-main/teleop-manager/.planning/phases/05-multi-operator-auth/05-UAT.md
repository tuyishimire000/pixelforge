---
status: diagnosed
phase: 05-multi-operator-auth
source: [05-01-SUMMARY.md, 05-02-SUMMARY.md]
started: 2026-02-11T12:00:00Z
updated: 2026-02-11T12:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Cached Operator Picker on Login
expected: On the login screen, if any operators have previously logged in on this station, their names/emails appear as clickable cards above the login form. Cards show a user icon, display name, and email.
result: pass

### 2. Fast Switch via Card Tap
expected: Tapping a cached operator card attempts silent token refresh. If the token is still valid, the operator is logged in instantly without entering a password — the app transitions directly to the task queue.
result: pass

### 3. Expired Token Password Fallback
expected: If a cached operator's token has expired, tapping their card shows an error message and pre-fills the email field in the login form. The operator only needs to type their password to log back in.
result: pass

### 4. Switch Operator from Header
expected: Clicking "Switch Operator" from the operator badge dropdown in the header navigates to the login/picker screen. The current operator's session is preserved in cache (not deleted) — their card appears in the picker for fast re-login.
result: issue
reported: "Yes, however the dropdown is ugly. I do not like how it is a deteched kind."
severity: cosmetic

### 5. Full Logout Removes Cache
expected: Clicking "Logout" from the operator badge dropdown fully signs out and removes the operator's cached session. After logout, that operator's card no longer appears in the picker — they must enter email and password to log in again.
result: pass

### 6. Task Context Cleared on Switch
expected: After switching operators (either via card tap or Switch Operator), the task queue resets — no task is selected, and the new operator sees their own assigned collections. The previous operator's selected task does not carry over.
result: pass

### 7. Legacy Session Migration
expected: If the station previously had a single-operator session (pre-multi-operator update), launching the app auto-migrates that session. The previously logged-in operator appears as a cached operator card on the login screen without any manual steps.
result: pass

### 8. Remove Cached Operator
expected: Each cached operator card has an X/remove button. Clicking it removes that operator from the cached list. The card disappears and they must enter full credentials next time.
result: pass

## Summary

total: 8
passed: 7
issues: 1
pending: 0
skipped: 0

## Gaps

- truth: "Operator badge dropdown looks polished and visually integrated"
  status: failed
  reason: "User reported: Yes, however the dropdown is ugly. I do not like how it is a deteched kind."
  severity: cosmetic
  test: 4
  root_cause: "DropdownMenu trigger uses variant='ghost' with no open-state visual feedback, DropdownMenuContent has weak border/shadow and no arrow pointer connecting it to trigger. sideOffset=4 too tight. Only dropdown in app — ServiceStatusIndicator (Popover) has better anchoring with arrow."
  artifacts:
    - path: "station/src/components/operator-badge.tsx"
      issue: "Ghost trigger with no open-state styling, dropdown feels disconnected"
    - path: "station/src/components/ui/dropdown-menu.tsx"
      issue: "DropdownMenuContent has subtle border-border, soft shadow, no arrow support"
  missing:
    - "Add data-[state=open] styling to trigger button for visual continuity"
    - "Increase sideOffset from 4 to 8 for better breathing room"
    - "Strengthen border/shadow on dropdown content for clearer visual hierarchy"
  debug_session: ""
