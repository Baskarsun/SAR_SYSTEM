"""
Event Bus — Redis Streams.
Publishes and consumes events across SAR agent boundaries.

Channels (from sar_config.yml):
  aml.alerts        — new scored alerts from Alert Ingestion Agent
  aml.model_retrain — model retraining completion events from AML system
  sar.case_events   — case state transitions (SP captured, case status changed)
  sar.hil_requests  — human-in-loop approval requests
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from ..configs.loader import get_config
from ..memory.hot import get_redis


def _channel(name: str) -> str:
    cfg = get_config()
    return cfg["event_bus"]["channels"][name]


def _trim_stream(r, stream_key: str) -> None:
    cfg = get_config()
    maxlen = cfg["event_bus"]["max_stream_length"]
    r.xtrim(stream_key, maxlen=maxlen, approximate=True)


# ── Publishers ────────────────────────────────────────────────────────

def publish_alert(alert_data: dict[str, Any]) -> str:
    """Publish a scored alert to the aml.alerts stream. Returns stream entry ID."""
    r = get_redis()
    stream = _channel("alerts")
    entry_id = r.xadd(stream, {"payload": json.dumps(alert_data)})
    _trim_stream(r, stream)
    return entry_id


def publish_case_event(
    event_type: str,
    case_id: str,
    payload: dict[str, Any] | None = None,
) -> str:
    """Publish a case lifecycle event to sar.case_events."""
    r = get_redis()
    stream = _channel("case_events")
    data = {
        "event_type": event_type,
        "case_id": case_id,
        "timestamp": str(time.time()),
        "payload": json.dumps(payload or {}),
    }
    entry_id = r.xadd(stream, data)
    _trim_stream(r, stream)
    return entry_id


def publish_hil_request(
    case_id: str,
    sp_id: str,
    hil_token: str,
    sp_row_id: int,
    summary: dict[str, Any],
) -> str:
    """Publish a HIL approval request to sar.hil_requests."""
    r = get_redis()
    stream = _channel("hil_requests")
    data = {
        "case_id": case_id,
        "sp_id": sp_id,
        "hil_token": hil_token,
        "sp_row_id": str(sp_row_id),
        "summary": json.dumps(summary),
        "timestamp": str(time.time()),
    }
    entry_id = r.xadd(stream, data)
    _trim_stream(r, stream)
    return entry_id


def publish_model_retrain_event(
    model_name: str,
    old_version: str,
    new_version: str,
    retrain_cycle: int,
) -> str:
    """Publish a model retraining completion event to aml.model_retrain."""
    r = get_redis()
    stream = _channel("model_retrain")
    data = {
        "model_name": model_name,
        "old_version": old_version,
        "new_version": new_version,
        "retrain_cycle": str(retrain_cycle),
        "timestamp": str(time.time()),
    }
    entry_id = r.xadd(stream, data)
    _trim_stream(r, stream)
    return entry_id


# ── Consumer Group Management ─────────────────────────────────────────

def ensure_consumer_group(stream_name: str) -> None:
    """Create the SAR consumer group on a stream if it does not exist."""
    r = get_redis()
    cfg = get_config()
    group = cfg["event_bus"]["consumer_group"]
    try:
        r.xgroup_create(stream_name, group, id="0", mkstream=True)
    except Exception as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def ensure_all_consumer_groups() -> None:
    """Ensure consumer groups exist on all SAR streams (call at startup)."""
    cfg = get_config()
    for channel_key in cfg["event_bus"]["channels"].values():
        ensure_consumer_group(channel_key)


# ── Consumer ──────────────────────────────────────────────────────────

def consume_stream(
    channel_key: str,
    consumer_name: str,
    handler: Callable[[dict[str, Any]], None],
    batch_size: int = 10,
    block_ms: int = 2000,
) -> None:
    """
    Blocking consumer loop for a Redis Stream channel.
    Calls handler(message_dict) for each message, then ACKs it.
    Runs indefinitely — wrap in a thread or process.
    """
    r = get_redis()
    cfg = get_config()
    group = cfg["event_bus"]["consumer_group"]
    ensure_consumer_group(channel_key)

    while True:
        try:
            results = r.xreadgroup(
                groupname=group,
                consumername=consumer_name,
                streams={channel_key: ">"},
                count=batch_size,
                block=block_ms,
            )
            if not results:
                continue

            for _stream, messages in results:
                for msg_id, msg_data in messages:
                    try:
                        payload = {k: v for k, v in msg_data.items()}
                        handler(payload)
                        r.xack(channel_key, group, msg_id)
                    except Exception as exc:
                        # Log but do not ACK — message stays in PEL for retry
                        import structlog
                        log = structlog.get_logger()
                        log.error("stream_handler_error",
                                  channel=channel_key, msg_id=msg_id, error=str(exc))

        except Exception as exc:
            import structlog
            structlog.get_logger().error("stream_consumer_error",
                                          channel=channel_key, error=str(exc))
            time.sleep(1)


def read_recent_events(channel_key: str, count: int = 50) -> list[dict]:
    """Read the most recent N events from a stream (for debugging/dashboard)."""
    r = get_redis()
    messages = r.xrevrange(channel_key, count=count)
    return [
        {"id": msg_id, **{k: v for k, v in data.items()}}
        for msg_id, data in messages
    ]
