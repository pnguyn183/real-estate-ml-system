"""At-least-once outbox delivery with leasing, bounded backoff and idempotent graph writes."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from shared_data.config import DatabaseSettings
from shared_data.db import write_transaction
from shared_data.graph import (
    GraphProjectionError,
    GraphTargetError,
    GraphUnavailable,
    Neo4jProjection,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerResult:
    state: str
    event_id: str | None = None
    attempts: int = 0


def _claim(settings: DatabaseSettings, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
    with write_transaction(settings) as connection:
        row = connection.execute(
            """WITH candidate AS (
                 SELECT event_id
                 FROM shared_data_outbox
                 WHERE status = 'pending'
                   AND next_attempt_at <= now()
                   AND (lease_until IS NULL OR lease_until < now())
                 ORDER BY created_at, event_id
                 FOR UPDATE SKIP LOCKED
                 LIMIT 1
               )
               UPDATE shared_data_outbox AS events
               SET lease_owner = %s,
                   lease_until = now() + (%s * interval '1 second'),
                   attempts = attempts + 1
               FROM candidate
               WHERE events.event_id = candidate.event_id
               RETURNING events.event_id, events.event_type, events.entity_id,
                         events.payload, events.attempts""",
            (worker_id, lease_seconds),
        ).fetchone()
        if row is None:
            return None
        return {
            "event_id": str(row[0]),
            "event_type": row[1],
            "entity_id": str(row[2]),
            "payload": row[3],
            "attempts": int(row[4]),
        }


def _acknowledge(settings: DatabaseSettings, worker_id: str, event_id: str) -> None:
    with write_transaction(settings) as connection:
        updated = connection.execute(
            """UPDATE shared_data_outbox
               SET status = 'processed', processed_at = now(), lease_owner = NULL,
                   lease_until = NULL, last_error = NULL
               WHERE event_id = %s AND lease_owner = %s AND status = 'pending'""",
            (event_id, worker_id),
        )
        if updated.rowcount != 1:
            raise RuntimeError("Outbox lease was lost before acknowledgement.")


def _retry(
    settings: DatabaseSettings,
    worker_id: str,
    event_id: str,
    attempts: int,
    error_name: str,
    permanent: bool,
) -> None:
    delay = min(2 ** min(max(attempts - 1, 0), 9), 300)
    with write_transaction(settings) as connection:
        updated = connection.execute(
            """UPDATE shared_data_outbox
               SET status = %s, next_attempt_at = now() + (%s * interval '1 second'),
                   lease_owner = NULL, lease_until = NULL, last_error = %s
               WHERE event_id = %s AND lease_owner = %s AND status = 'pending'""",
            ("failed" if permanent else "pending", delay, error_name, event_id, worker_id),
        )
        if updated.rowcount != 1:
            raise RuntimeError("Outbox lease was lost before retry scheduling.")


def requeue_failed_event(
    event_id: str,
    *,
    settings: DatabaseSettings | None = None,
) -> None:
    from shared_data.config import database_settings

    selected = settings or database_settings()
    try:
        identity = uuid.UUID(event_id)
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError("event_id must be a UUID.") from error
    with write_transaction(selected) as connection:
        updated = connection.execute(
            """UPDATE shared_data_outbox
               SET status = 'pending', attempts = 0, next_attempt_at = now(),
                   lease_owner = NULL, lease_until = NULL, last_error = NULL,
                   processed_at = NULL
               WHERE event_id = %s AND status = 'failed'""",
            (identity,),
        )
        if updated.rowcount != 1:
            raise ValueError("No permanently failed outbox event matched event_id.")


def run_once(
    *,
    settings: DatabaseSettings | None = None,
    graph: Neo4jProjection | None = None,
    worker_id: str | None = None,
    lease_seconds: int = 45,
) -> WorkerResult:
    from shared_data.config import database_settings

    selected = settings or database_settings()
    projection = graph or Neo4jProjection()
    identity = worker_id or str(uuid.uuid4())
    if not 1 <= lease_seconds <= 300:
        raise ValueError("lease_seconds must be between 1 and 300.")
    event = _claim(selected, identity, lease_seconds)
    if event is None:
        return WorkerResult("idle")
    try:
        projection.apply_event(event["event_type"], event["entity_id"], event["payload"])
    except (GraphProjectionError, GraphTargetError, GraphUnavailable) as error:
        permanent = isinstance(error, GraphProjectionError)
        _retry(selected, identity, event["event_id"], event["attempts"],
               type(error).__name__, permanent)
        logger.warning(
            "Graph outbox delivery %s for event %s (attempt %s).",
            "failed permanently" if permanent else "scheduled for retry",
            event["event_id"], event["attempts"],
        )
        return WorkerResult("failed" if permanent else "retry", event["event_id"], event["attempts"])
    _acknowledge(selected, identity, event["event_id"])
    return WorkerResult("processed", event["event_id"], event["attempts"])


def run_forever(poll_seconds: float = 1.0) -> None:
    if not 0.1 <= poll_seconds <= 60:
        raise ValueError("poll_seconds must be between 0.1 and 60.")
    while True:
        result = run_once()
        if result.state == "idle":
            time.sleep(poll_seconds)
