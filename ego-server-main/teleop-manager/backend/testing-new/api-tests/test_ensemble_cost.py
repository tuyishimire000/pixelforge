"""Unit tests for ensemble cost accounting helpers."""

from core.ensemble.cost import compute_cost, estimate_batch_cost


def test_compute_cost_batch_mode_applies_discount() -> None:
    standard = compute_cost("claude-sonnet-4-5-20250929", 20_000, 5_000)
    batched = compute_cost(
        "claude-sonnet-4-5-20250929",
        20_000,
        5_000,
        batch_mode=True,
    )
    assert batched == standard * 0.5


def test_compute_cost_service_tier_batch_applies_discount() -> None:
    standard = compute_cost("gemini-2.5-pro", 10_000, 2_000)
    batched = compute_cost(
        "gemini-2.5-pro",
        10_000,
        2_000,
        service_tier="batch",
    )
    assert batched == standard * 0.5


def test_estimate_batch_cost_honors_batch_adapters() -> None:
    standard = estimate_batch_cost(
        10,
        adapter_names=["claude", "gemini"],
    )
    batched = estimate_batch_cost(
        10,
        adapter_names=["claude", "gemini"],
        batch_adapters=["claude", "gemini"],
    )
    assert batched < standard
