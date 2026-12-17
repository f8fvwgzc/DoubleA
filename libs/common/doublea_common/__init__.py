"""Shared code for DoubleA services."""

import os


def env_flag(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def non_agentic() -> bool:
    """NON_AGENTIC=TRUE (from ConfigMap doublea-flags) turns every agentic flow off.
    Default is TRUE so a missing flag is the safe, non-agentic mode."""
    return env_flag("NON_AGENTIC", default=True)
