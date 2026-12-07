"""Redis Pub/Sub event broadcaster and async Server-Sent Events (SSE) stream generator."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncGenerator

from django.conf import settings
import redis
import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

_sync_redis_client: redis.Redis | None = None


def _get_sync_redis() -> redis.Redis:
    global _sync_redis_client
    if _sync_redis_client is None:
        _sync_redis_client = redis.Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    return _sync_redis_client


def channel_name_for(junction_id: str) -> str:
    return f"interlock:junction:{junction_id}"


def publish_junction_update(junction_id: str, payload: dict[str, Any]) -> None:
    """Best-effort Redis Pub/Sub publish called inside `transaction.on_commit`.

    Never raises into HTTP callers so database safety commits remain 100% resilient
    even during transient broker restarts.
    """
    try:
        client = _get_sync_redis()
        message = json.dumps({"type": "junction_update", "junction": payload})
        client.publish(channel_name_for(junction_id), message)
        client.publish("interlock:all", message)
    except Exception as exc:  # pragma: no cover - defensive broker resilience
        logger.warning("Redis publish skipped for %s: %s", junction_id, exc)


def check_redis_health() -> bool:
    try:
        return bool(_get_sync_redis().ping())
    except Exception:
        return False


async def sse_junction_stream(
    junction_id: str,
    initial_payload: dict[str, Any],
) -> AsyncGenerator[str, None]:
    """Streams initial junction snapshot followed by live Redis Pub/Sub updates & heartbeats."""
    yield f"event: snapshot\ndata: {json.dumps(initial_payload)}\n\n"

    client: aioredis.Redis | None = None
    pubsub: Any = None
    try:
        client = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2.0,
        )
        pubsub = client.pubsub()
        await pubsub.subscribe(channel_name_for(junction_id))

        while True:
            try:
                msg = await asyncio.wait_for(
                    pubsub.get_message(ignore_subscribe_messages=True, timeout=5.0),
                    timeout=8.0,
                )
            except asyncio.TimeoutError:
                msg = None

            if msg and msg.get("type") == "message" and msg.get("data"):
                raw = msg["data"]
                parsed = json.loads(raw)
                snapshot = parsed.get("junction", parsed)
                yield f"event: update\ndata: {json.dumps(snapshot)}\n\n"
            else:
                yield ": heartbeat\n\n"
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("SSE Redis stream interrupted for %s: %s", junction_id, exc)
        yield f"event: stream_warning\ndata: {json.dumps({'detail': str(exc)})}\n\n"
    finally:
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(channel_name_for(junction_id))
                await pubsub.close()
            except Exception:
                pass
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                pass
