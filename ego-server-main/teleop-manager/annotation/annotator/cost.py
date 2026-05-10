"""Per-adapter cost computation and canonical model IDs.

Model IDs are defined here as the **single source of truth** so that
adapter modules and the pricing table can never drift apart.  Pricing
constants reflect early 2026 rates per RESEARCH.md.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# ── Canonical model IDs (single source of truth) ─────────────────
# Adapters import these instead of hardcoding their own strings.
# Use the short alias so the API always resolves to the latest snapshot.
CLAUDE_MODEL_ID = "claude-sonnet-4-5-20250929"
GEMINI_MODEL_ID = "gemini-2.5-pro"
GEMINI_FLASH_MODEL_ID = "gemini-2.5-flash-lite"
GPT5_MINI_MODEL_ID = "gpt-5-mini"

# ── Pricing (USD per 1M tokens) ──────────────────────────────────
# Keys use a *prefix* that ``compute_cost`` will match against.
# This means dated snapshots (e.g. "claude-sonnet-4-5-20250929") and
# alias forms (e.g. "claude-sonnet-4-5") both hit the same rate.
_PRICING_BY_PREFIX: list[tuple[str, dict[str, float]]] = [
    ("gemini-2.5-pro",        {"input_per_1m": 1.25, "output_per_1m": 10.00}),
    ("gemini-2.5-flash-lite", {"input_per_1m": 0.10, "output_per_1m": 0.40}),
    ("gemini-2.0-flash",      {"input_per_1m": 0.10, "output_per_1m": 0.40}),
    ("claude-sonnet-4-5",     {"input_per_1m": 3.00, "output_per_1m": 15.00}),
    ("gpt-5-mini",               {"input_per_1m": 1.25, "output_per_1m": 10.00}),
]

# ── Batch API discounts (multipliers) ─────────────────────────────
# Applied only when requests are executed via provider batch APIs.
# As of early 2026, supported providers bill batch at ~50% of standard.
_BATCH_MULTIPLIER_BY_PREFIX: list[tuple[str, float]] = [
    ("gemini-2.5-pro", 0.5),
    ("gemini-2.5-flash-lite", 0.5),
    ("gemini-2.0-flash", 0.5),
    ("claude-sonnet-4-5", 0.5),
    ("gpt-5-mini", 0.5),
]


def compute_cost(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    *,
    service_tier: str | None = None,
    batch_mode: bool = False,
) -> float:
    """Compute USD cost for a VLM API call.

    Matches *model_id* against known prefixes so that dated snapshots
    (``claude-sonnet-4-5-20250929``) and aliases (``claude-sonnet-4-5``)
    both resolve to the correct pricing tier.

    Parameters
    ----------
    model_id:
        Model identifier (exact ID or alias).
    input_tokens:
        Number of input (prompt) tokens.
    output_tokens:
        Number of output (completion) tokens.
    service_tier:
        Optional provider-reported service tier (e.g. ``"batch"``).
    batch_mode:
        Whether this call was executed via a provider batch API.

    Returns
    -------
    float
        Cost in USD.  Returns ``0.0`` with a warning if *model_id*
        cannot be matched.
    """
    rates = _match_pricing(model_id)
    if rates is None:
        logger.warning("Unknown model_id %r for cost computation; returning $0.00", model_id)
        return 0.0

    input_cost = (input_tokens / 1_000_000) * rates["input_per_1m"]
    output_cost = (output_tokens / 1_000_000) * rates["output_per_1m"]
    total = input_cost + output_cost

    if batch_mode or (service_tier or "").strip().lower() == "batch":
        multiplier = _match_batch_multiplier(model_id)
        if multiplier is not None:
            total *= multiplier

    return total


def _match_pricing(model_id: str) -> dict[str, float] | None:
    """Find pricing rates by prefix match against *model_id*."""
    for prefix, rates in _PRICING_BY_PREFIX:
        if model_id.startswith(prefix):
            return rates
    return None


def _match_batch_multiplier(model_id: str) -> float | None:
    """Find batch pricing multiplier by prefix match against *model_id*."""
    for prefix, multiplier in _BATCH_MULTIPLIER_BY_PREFIX:
        if model_id.startswith(prefix):
            return multiplier
    return None


def format_cost_summary(adapter_results: dict[str, dict]) -> dict:
    """Aggregate per-adapter cost information.

    Parameters
    ----------
    adapter_results:
        ``{adapter_name: {"model_id": str, "input_tokens": int,
        "output_tokens": int, "cost_usd": float, ...}}``.

    Returns
    -------
    dict
        ``{"per_adapter": {name: cost, ...}, "total": float}``.
    """
    per_adapter: dict[str, float] = {}
    total = 0.0

    for name, info in adapter_results.items():
        cost = info.get("cost_usd", 0.0)
        per_adapter[name] = cost
        total += cost

    return {"per_adapter": per_adapter, "total": round(total, 6)}


# ── Approximate cost estimation per episode ──

# Conservative estimates based on typical episode (30-60s, ~30fps):
# ~200 grid frames, ~300 input tokens per frame (images + text), ~50 output tokens per frame
_ESTIMATED_INPUT_TOKENS_PER_ADAPTER = 20_000
_ESTIMATED_OUTPUT_TOKENS_PER_ADAPTER = 5_000

_ESTIMATED_MODEL_BY_ADAPTER = {
    "claude": CLAUDE_MODEL_ID,
    "gemini": GEMINI_MODEL_ID,
    "gpt": GPT5_MINI_MODEL_ID,
}


def _estimate_cost_per_episode(
    adapter_names: list[str],
    *,
    batch_adapters: set[str] | None = None,
) -> float:
    total = 0.0
    batch_adapters = batch_adapters or set()
    for name in adapter_names:
        model_id = _ESTIMATED_MODEL_BY_ADAPTER.get(name)
        if not model_id:
            logger.warning("Unknown adapter %r for cost estimate; skipping", name)
            continue
        total += compute_cost(
            model_id,
            _ESTIMATED_INPUT_TOKENS_PER_ADAPTER,
            _ESTIMATED_OUTPUT_TOKENS_PER_ADAPTER,
            batch_mode=name in batch_adapters,
        )
    return total


def estimate_batch_cost(
    episode_count: int,
    adapter_names: list[str] | None = None,
    batch_adapters: list[str] | None = None,
) -> float:
    """Estimate total USD cost for a batch of episodes.

    This is a rough estimate (~$0.30-0.35 per episode) used for budget
    cap validation before triggering the pipeline.
    """
    if adapter_names is None:
        adapter_names = list(_ESTIMATED_MODEL_BY_ADAPTER.keys())

    per_episode_cost = _estimate_cost_per_episode(
        adapter_names,
        batch_adapters=set(batch_adapters or []),
    )
    return round(per_episode_cost * episode_count, 2)
