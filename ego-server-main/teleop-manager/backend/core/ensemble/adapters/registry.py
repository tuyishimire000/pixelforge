"""Adapter discovery and configuration from environment variables.

API keys are read directly from ``os.environ`` (like MINIO_* vars in
``config.py``), NOT from the TELEOP_-prefixed Settings model.
"""

from __future__ import annotations

import logging
import os

from core.ensemble.adapters.base import VLMAdapter

logger = logging.getLogger(__name__)

# Minimum number of adapters required to run the ensemble pipeline.
MIN_REQUIRED_ADAPTERS = 2

# Mapping: env var name -> (adapter module path, class name, adapter name)
_ADAPTER_REGISTRY: list[tuple[str, str, str, str]] = [
    ("GEMINI_API_KEY", "core.ensemble.adapters.gemini", "GeminiAdapter", "gemini"),
    ("ANTHROPIC_API_KEY", "core.ensemble.adapters.claude", "ClaudeAdapter", "claude"),
    ("OPENAI_API_KEY", "core.ensemble.adapters.gpt", "GPTAdapter", "gpt"),
]


def get_enabled_adapters() -> list[VLMAdapter]:
    """Discover and instantiate adapters whose API keys are configured.

    Returns
    -------
    list[VLMAdapter]
        Instantiated adapters for which the corresponding API key
        environment variable is set. Logs a warning if fewer than the
        required number of adapters are available.
    """
    adapters: list[VLMAdapter] = []

    for env_var, module_path, class_name, adapter_name in _ADAPTER_REGISTRY:
        api_key = os.environ.get(env_var)
        if api_key:
            try:
                import importlib

                mod = importlib.import_module(module_path)
                cls = getattr(mod, class_name)
                adapters.append(cls(api_key=api_key))
                logger.info("Enabled %s adapter (key from %s)", adapter_name, env_var)
            except Exception:
                logger.exception("Failed to instantiate %s adapter", adapter_name)
        else:
            logger.debug("Skipping %s adapter: %s not set", adapter_name, env_var)

    if len(adapters) < MIN_REQUIRED_ADAPTERS:
        logger.warning(
            "Only %d/%d VLM adapters enabled. "
            "Pipeline requires at least %d (GEMINI_API_KEY, ANTHROPIC_API_KEY).",
            len(adapters),
            MIN_REQUIRED_ADAPTERS,
            MIN_REQUIRED_ADAPTERS,
        )

    return adapters


def get_adapter_by_name(name: str) -> VLMAdapter | None:
    """Return a specific adapter if its API key is configured.

    Parameters
    ----------
    name:
        Adapter name: ``"gemini"``, ``"claude"``, or ``"gpt"``.

    Returns
    -------
    VLMAdapter | None
        Instantiated adapter, or *None* if the key is missing.
    """
    for env_var, module_path, class_name, adapter_name in _ADAPTER_REGISTRY:
        if adapter_name == name:
            api_key = os.environ.get(env_var)
            if api_key:
                import importlib

                mod = importlib.import_module(module_path)
                cls = getattr(mod, class_name)
                return cls(api_key=api_key)
            return None

    logger.warning("Unknown adapter name: %r", name)
    return None
