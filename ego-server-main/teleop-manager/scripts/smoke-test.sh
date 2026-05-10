#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
# Smoke test for teleop-manager API
#
# Validates that a deployment is healthy by checking critical endpoints.
# Works against any environment (local, staging, production).
#
# Usage:
#   ./scripts/smoke-test.sh https://staging-api.verlet.co
#   ./scripts/smoke-test.sh https://staging-api.verlet.co abc1234  # also verify BUILD_SHA
#   ./scripts/smoke-test.sh http://localhost:8000
# ─────────────────────────────────────────────────────────────
set -euo pipefail

BASE_URL="${1:?Usage: smoke-test.sh <base-url> [expected-sha]}"
EXPECTED_SHA="${2:-}"

# Strip trailing slash
BASE_URL="${BASE_URL%/}"

FAILED=0
PASSED=0
TOTAL=0

check() {
    local name="$1" method="$2" url="$3" expected_status="$4"
    TOTAL=$((TOTAL + 1))
    actual=$(curl -s -o /dev/null -w "%{http_code}" -X "$method" "$url" --max-time 10 2>/dev/null || echo "000")
    if [ "$actual" = "$expected_status" ]; then
        echo "  PASS  $name ($actual)"
        PASSED=$((PASSED + 1))
    else
        echo "  FAIL  $name (expected $expected_status, got $actual)"
        FAILED=$((FAILED + 1))
    fi
}

# ── Wait for deployment to be ready ────────────────────────────
echo "Smoke testing $BASE_URL"

if [ -n "$EXPECTED_SHA" ]; then
    echo "Waiting for BUILD_SHA=$EXPECTED_SHA (max 10 min)..."
    for i in $(seq 1 60); do
        sha=$(curl -sf "$BASE_URL/health/version" --max-time 5 2>/dev/null | grep -o "\"sha\":\"[^\"]*\"" | cut -d'"' -f4 || echo "")
        if [ "$sha" = "$EXPECTED_SHA" ]; then
            echo "Deploy confirmed: SHA=$sha"
            break
        fi
        if [ "$i" = "60" ]; then
            echo "TIMEOUT: SHA did not match after 10 minutes (last seen: $sha)"
            exit 1
        fi
        sleep 10
    done
else
    echo "Waiting for health endpoint (max 5 min)..."
    for i in $(seq 1 30); do
        status=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL/health" --max-time 5 2>/dev/null || echo "000")
        if [ "$status" = "200" ]; then
            echo "Service is up"
            break
        fi
        if [ "$i" = "30" ]; then
            echo "TIMEOUT: Health endpoint not responding after 5 minutes"
            exit 1
        fi
        sleep 10
    done
fi

# ── Run checks ──────────────────────────────────────────────────
echo ""
echo "Running endpoint checks..."

check "GET /health"             GET  "$BASE_URL/health"             200
check "GET /health/deep"        GET  "$BASE_URL/health/deep"        200
check "GET /health/version"     GET  "$BASE_URL/health/version"     200
check "POST /auth/login (no body)" POST "$BASE_URL/api/v1/auth/login" 422
check "GET /tasks (no auth)"    GET  "$BASE_URL/api/v1/tasks"       401

# ── SHA verification ────────────────────────────────────────────
if [ -n "$EXPECTED_SHA" ]; then
    TOTAL=$((TOTAL + 1))
    sha=$(curl -sf "$BASE_URL/health/version" --max-time 5 2>/dev/null | grep -o "\"sha\":\"[^\"]*\"" | cut -d'"' -f4 || echo "")
    if [ "$sha" = "$EXPECTED_SHA" ]; then
        echo "  PASS  BUILD_SHA matches ($sha)"
        PASSED=$((PASSED + 1))
    else
        echo "  FAIL  BUILD_SHA mismatch (expected $EXPECTED_SHA, got $sha)"
        FAILED=$((FAILED + 1))
    fi
fi

# ── Summary ─────────────────────────────────────────────────────
echo ""
echo "Results: $PASSED/$TOTAL passed, $FAILED failed"

if [ "$FAILED" -gt 0 ]; then
    echo "SMOKE TEST FAILED"
    exit 1
fi

echo "SMOKE TEST PASSED"
exit 0
