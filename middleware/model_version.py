"""
Model Version Capture Middleware.
Intercepts HTTP responses from the AML Topology Detection System and extracts
the X-Model-Version header. Stores versions in Redis (hot) and PostgreSQL (warm).

Every AML API call MUST go through this middleware to ensure full audit coverage.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ..configs.loader import get_config
from ..memory.hot import get_redis, _sar_key


# ── Version Header Parsing ────────────────────────────────────────────

# Header format example: "gbdt:lgb_v3.2;gnn:gnn_v2.1;lstm:lstm_v4.0;seq:seq_v1.5"
_VERSION_PATTERN = re.compile(r"(\w+):([^\s;]+)")

# Known model AUROCs (from ARCHITECTURE.md) — used when header omits AUROC
_DEPLOYED_AUROCS: dict[str, float] = {
    "gbdt": 0.8799,
    "gnn":  0.6526,
    "lstm": 0.9990,
    "seq":  1.0000,
}

_SYNTHETIC_TRAINED = {"gbdt", "gnn", "seq"}  # models trained on synthetic data


def parse_version_header(header_value: str | None) -> dict[str, Any]:
    """
    Parse an X-Model-Version header into a structured dict.
    Returns empty dict if header is absent.

    Example header: "gbdt:lgb_v3.2;gnn:gnn_v2.1;lstm:lstm_v4.0;ppo:ppo_v1.3"
    """
    if not header_value:
        return {}

    versions: dict[str, Any] = {}
    for match in _VERSION_PATTERN.finditer(header_value):
        model, version_id = match.group(1), match.group(2)
        versions[model] = {
            "version": version_id,
            "auroc": _DEPLOYED_AUROCS.get(model),
            "trained_on": "synthetic" if model in _SYNTHETIC_TRAINED else "real",
        }

    return versions


def cache_model_versions(case_id: str, endpoint: str, versions: dict[str, Any]) -> None:
    """Cache the extracted versions in Redis for fast mid-case access."""
    r = get_redis()
    cfg = get_config()
    key = _sar_key(f"case:{case_id}:model_versions:{endpoint}")
    ttl = cfg["redis"]["default_ttl_seconds"]
    r.setex(key, ttl, json.dumps(versions))


def get_cached_model_versions(case_id: str, endpoint: str) -> dict[str, Any] | None:
    r = get_redis()
    raw = r.get(_sar_key(f"case:{case_id}:model_versions:{endpoint}"))
    return json.loads(raw) if raw else None


def merge_versions(existing: dict, new: dict) -> dict:
    """Merge version dicts, preferring newer entries for the same model key."""
    merged = {**existing}
    merged.update(new)
    return merged


# ── Instrumented HTTP Client ──────────────────────────────────────────

class AMLAPIClient:
    """
    HTTP client for the AML Topology Detection System REST API.
    Automatically captures X-Model-Version headers on every response
    and accumulates versions for the current case.
    """

    def __init__(self, case_id: str):
        self.case_id = case_id
        cfg = get_config()
        aml = cfg["aml_api"]
        self._base_url = aml["base_url"].rstrip("/")
        self._timeout = aml["timeout_seconds"]
        self._max_retries = aml["max_retries"]
        self._backoff = aml["retry_backoff_factor"]
        self._endpoints = aml["endpoints"]
        self._accumulated_versions: dict[str, Any] = {}

    def _call(self, endpoint_key: str, payload: dict) -> dict[str, Any]:
        """Make a single POST call with retry and version capture."""
        import time

        url = self._base_url + self._endpoints[endpoint_key]
        attempt = 0
        last_exc: Exception | None = None

        while attempt <= self._max_retries:
            try:
                response = httpx.post(
                    url,
                    json=payload,
                    timeout=self._timeout,
                )
                response.raise_for_status()

                # Capture model version from response header
                version_header = response.headers.get("X-Model-Version")
                parsed = parse_version_header(version_header)
                if parsed:
                    self._accumulated_versions = merge_versions(
                        self._accumulated_versions, parsed
                    )
                    cache_model_versions(self.case_id, endpoint_key, parsed)

                return response.json()

            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                last_exc = exc
                attempt += 1
                if attempt <= self._max_retries:
                    time.sleep(self._backoff ** attempt)
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(
                    f"AML API {endpoint_key} returned {exc.response.status_code}"
                ) from exc

        raise RuntimeError(
            f"AML API {endpoint_key} failed after {self._max_retries} retries: {last_exc}"
        )

    # ── Endpoint Methods ──────────────────────────────────────────────

    def score_transaction(self, transaction: dict) -> dict:
        return self._call("score_transaction", transaction)

    def analyze_sequence(self, account_id: str, history: list[dict]) -> dict:
        return self._call("analyze_sequence", {"account_id": account_id, "history": history})

    def predict_links(self, account_ids: list[str]) -> dict:
        return self._call("predict_links", {"account_ids": account_ids})

    def graph_analyze(self, graph_data: dict) -> dict:
        return self._call("graph_analyze", graph_data)

    def consolidate_risks(self, account_id: str) -> dict:
        return self._call("consolidate_risks", {"account_id": account_id})

    def health_check(self) -> dict:
        try:
            response = httpx.get(
                self._base_url + self._endpoints["health"],
                timeout=5,
            )
            return {"status": "ok", "code": response.status_code}
        except Exception as exc:
            return {"status": "error", "detail": str(exc)}

    @property
    def accumulated_versions(self) -> dict[str, Any]:
        """All model versions seen across API calls for this case session."""
        return dict(self._accumulated_versions)

    def detect_version_drift(self, ingestion_versions: dict[str, Any]) -> dict:
        """
        Compare current accumulated versions against versions at ingestion time.
        Returns drift analysis for each model.
        """
        drifts = {}
        for model, ingestion_data in ingestion_versions.items():
            current = self._accumulated_versions.get(model, {})
            ingestion_ver = ingestion_data.get("version")
            current_ver = current.get("version")
            if ingestion_ver and current_ver and ingestion_ver != current_ver:
                drifts[model] = {
                    "ingestion_version": ingestion_ver,
                    "current_version": current_ver,
                    "drifted": True,
                }
        return {
            "has_drift": bool(drifts),
            "drifted_models": drifts,
        }
