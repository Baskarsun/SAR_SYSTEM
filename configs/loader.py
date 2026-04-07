"""
Configuration loader — reads sar_config.yml and merges environment variable overrides.
Environment variable format: SAR_<SECTION>_<KEY> (uppercase, underscores).
Example: SAR_POSTGRES_DSN overrides postgres.dsn
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


_CONFIG_PATH = Path(__file__).parent / "sar_config.yml"


@lru_cache(maxsize=1)
def get_config() -> dict[str, Any]:
    with open(_CONFIG_PATH) as f:
        cfg = yaml.safe_load(f)

    # Merge environment variable overrides
    for key, value in os.environ.items():
        if not key.startswith("SAR_"):
            continue
        parts = key[4:].lower().split("_", 1)      # SAR_POSTGRES_DSN → ['postgres', 'dsn']
        if len(parts) == 2:
            section, field = parts
            if section in cfg and field in cfg[section]:
                cfg[section][field] = value

    # Always resolve MISTRAL_API_KEY from environment
    api_key = os.environ.get("MISTRAL_API_KEY", "")
    if api_key:
        cfg.setdefault("mistral", {})["api_key"] = api_key

    return cfg
