"""
core/event_bus.py — Thread-safe in-memory event bus (singleton).

Supported event types:
    signal_detected, anomaly_raised, agent_thought, action_proposed,
    action_executed, recovery_event, cycle_complete

The internal queue is bounded (deque with maxlen) so a long-running app
cannot leak memory by accumulating events forever.
"""

import logging
import os
import threading
import time
from collections import deque
from typing import Any

logger = logging.getLogger(__name__)

VALID_EVENT_TYPES = {
    "signal_detected",
    "anomaly_raised",
    "agent_thought",
    "action_proposed",
    "action_executed",
    "recovery_event",
    "cycle_complete",
}

# Default cap; override with EVENT_BUS_MAX env var.
_DEFAULT_MAXLEN = 2000


class EventBus:
    """Simple in-memory publish/subscribe bus with a bounded queue."""

    def __init__(self, maxlen: int = _DEFAULT_MAXLEN) -> None:
        self._lock = threading.Lock()
        self._queue: deque[dict] = deque(maxlen=maxlen)

    def publish(self, event_type: str, data: Any) -> None:
        """Append an event to the queue (oldest events drop when full)."""
        if event_type not in VALID_EVENT_TYPES:
            logger.warning("Unknown event type '%s' — publishing anyway", event_type)
        event = {
            "event_type": event_type,
            "data": data,
            "ts": time.time(),
        }
        with self._lock:
            self._queue.append(event)
        logger.debug("EventBus published: %s", event_type)

    def subscribe(self, event_type: str) -> list[dict]:
        """Return all events of *event_type* currently in the buffer."""
        with self._lock:
            return [e for e in self._queue if e["event_type"] == event_type]

    def get_recent(self, limit: int = 50) -> list[dict]:
        """Return the last *limit* events across all types."""
        with self._lock:
            if limit >= len(self._queue):
                return list(self._queue)
            # Slice the right-hand tail of the deque.
            return list(self._queue)[-limit:]

    def clear(self) -> None:
        """Remove all events from the queue."""
        with self._lock:
            self._queue.clear()
        logger.debug("EventBus cleared")


def _maxlen_from_env() -> int:
    try:
        n = int(os.environ.get("EVENT_BUS_MAX", _DEFAULT_MAXLEN))
        return n if n > 0 else _DEFAULT_MAXLEN
    except (TypeError, ValueError):
        return _DEFAULT_MAXLEN


# Module-level singleton
bus = EventBus(maxlen=_maxlen_from_env())
