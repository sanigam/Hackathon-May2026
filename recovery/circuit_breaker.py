"""
recovery/circuit_breaker.py — Circuit-breaker pattern for external calls.

States
------
CLOSED    — Normal operation. Calls pass through; failures are counted.
OPEN      — Too many failures. All calls fail immediately with
            CircuitBreakerOpenError until the recovery timeout expires.
HALF_OPEN — Timeout elapsed. One probe call is allowed:
            • success → back to CLOSED
            • failure → back to OPEN (resets the timer)

Module-level registry
---------------------
Use ``get_breaker(name)`` to retrieve (or lazily create) a named breaker.
"""

import logging
import threading
import time
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
# Exceptions
# ------------------------------------------------------------------ #


class CircuitBreakerOpenError(Exception):
    """Raised when a call is attempted while the circuit is OPEN."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"CircuitBreaker '{name}' is OPEN — call rejected to protect downstream"
        )
        self.breaker_name = name


# ------------------------------------------------------------------ #
# States
# ------------------------------------------------------------------ #

_CLOSED = "CLOSED"
_OPEN = "OPEN"
_HALF_OPEN = "HALF_OPEN"


# ------------------------------------------------------------------ #
# CircuitBreaker
# ------------------------------------------------------------------ #


class CircuitBreaker:
    """Thread-safe circuit breaker for a single named resource.

    Parameters
    ----------
    name:              Human-readable identifier for this breaker.
    failure_threshold: Number of consecutive failures before opening.
    recovery_timeout:  Seconds to wait before probing in HALF_OPEN state.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: int = 300,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout

        self._state: str = _CLOSED
        self._failure_count: int = 0
        self._open_time: Optional[float] = None
        self._lock = threading.Lock()

        logger.info(
            "CircuitBreaker '%s' created — threshold=%d recovery=%ds",
            name, failure_threshold, recovery_timeout,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def call(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute *func* with circuit-breaker protection.

        Raises
        ------
        CircuitBreakerOpenError  if the circuit is OPEN and the timeout
                                  has not yet elapsed.
        Any exception raised by *func* itself (after recording the failure).
        """
        with self._lock:
            current_state = self._state

        if current_state == _OPEN:
            return self._handle_open_state(func, *args, **kwargs)

        if current_state == _HALF_OPEN:
            return self._handle_half_open(func, *args, **kwargs)

        # CLOSED — normal path
        return self._handle_closed(func, *args, **kwargs)

    def is_open(self) -> bool:
        """Return True if the breaker is currently in the OPEN state."""
        with self._lock:
            if self._state == _OPEN:
                if self._elapsed_since_open() >= self.recovery_timeout:
                    # Transition to HALF_OPEN
                    self._state = _HALF_OPEN
                    logger.info(
                        "CircuitBreaker '%s': OPEN → HALF_OPEN (timeout elapsed)",
                        self.name,
                    )
                    return False
                return True
            return False

    @property
    def state(self) -> str:
        """Current state string: CLOSED, OPEN, or HALF_OPEN."""
        with self._lock:
            return self._state

    # ------------------------------------------------------------------
    # State transition helpers
    # ------------------------------------------------------------------

    def _handle_closed(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as exc:
            self._on_failure()
            raise

    def _handle_open_state(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            elapsed = self._elapsed_since_open()
            if elapsed >= self.recovery_timeout:
                self._state = _HALF_OPEN
                logger.info(
                    "CircuitBreaker '%s': OPEN → HALF_OPEN after %.1fs",
                    self.name, elapsed,
                )
            else:
                remaining = self.recovery_timeout - elapsed
                logger.warning(
                    "CircuitBreaker '%s' is OPEN — %.1fs until probe (%.1fs elapsed)",
                    self.name, remaining, elapsed,
                )
                raise CircuitBreakerOpenError(self.name)

        # State transitioned to HALF_OPEN inside the lock; probe now
        return self._handle_half_open(func, *args, **kwargs)

    def _handle_half_open(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        logger.info("CircuitBreaker '%s': probing in HALF_OPEN state", self.name)
        try:
            result = func(*args, **kwargs)
            with self._lock:
                self._state = _CLOSED
                self._failure_count = 0
                self._open_time = None
            logger.info(
                "CircuitBreaker '%s': HALF_OPEN → CLOSED (probe succeeded)", self.name
            )
            return result
        except Exception as exc:
            with self._lock:
                self._state = _OPEN
                self._open_time = time.monotonic()
            logger.warning(
                "CircuitBreaker '%s': HALF_OPEN → OPEN (probe failed: %s)",
                self.name, exc,
            )
            raise

    def _on_success(self) -> None:
        with self._lock:
            self._failure_count = 0

    def _on_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            logger.warning(
                "CircuitBreaker '%s': failure %d/%d",
                self.name, self._failure_count, self.failure_threshold,
            )
            if self._failure_count >= self.failure_threshold:
                self._state = _OPEN
                self._open_time = time.monotonic()
                logger.error(
                    "CircuitBreaker '%s': CLOSED → OPEN after %d failures",
                    self.name, self._failure_count,
                )

    def _elapsed_since_open(self) -> float:
        """Seconds elapsed since the breaker was last opened (0 if not open)."""
        if self._open_time is None:
            return 0.0
        return time.monotonic() - self._open_time


# ------------------------------------------------------------------ #
# Module-level registry
# ------------------------------------------------------------------ #

_registry: dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()


def get_breaker(
    name: str,
    failure_threshold: int = 3,
    recovery_timeout: int = 300,
) -> CircuitBreaker:
    """Return the named CircuitBreaker, creating it with defaults if absent.

    The same instance is always returned for a given *name*, so multiple
    callers share the same state.
    """
    with _registry_lock:
        if name not in _registry:
            _registry[name] = CircuitBreaker(
                name=name,
                failure_threshold=failure_threshold,
                recovery_timeout=recovery_timeout,
            )
        return _registry[name]
