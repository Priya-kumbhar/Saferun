"""API keys, roles and rate limiting."""

import hashlib
import hmac
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from threading import Lock
from time import monotonic

ROLES = ("agent", "approver")  # one key has one role, so an agent cannot approve itself
MIN_KEY_LENGTH = 24
# Published on the home page of a demo. They protect nothing, by design.
DEMO_KEYS = {"agent": "demo-agent-key", "approver": "demo-approver-key"}


@dataclass(frozen=True)
class Client:
    name: str
    role: str


def _digest(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()


def load_clients(setting: str | None, demo: bool) -> dict[bytes, Client]:
    """Read "name:role:key,name:role:key". Error messages never contain a key."""
    entries = [entry.strip() for entry in (setting or "").split(",") if entry.strip()]
    if not entries:
        if not demo:
            raise ValueError("set SAFERUN_API_KEYS, or SAFERUN_DEMO=true for a public demo")
        return {_digest(key): Client(f"demo-{role}", role) for role, key in DEMO_KEYS.items()}

    clients: dict[bytes, Client] = {}
    for number, entry in enumerate(entries, 1):
        parts = entry.split(":", 2)
        if len(parts) != 3 or not parts[0] or parts[1] not in ROLES:
            raise ValueError(f"key entry {number} must be name:role:key, role agent or approver")
        name, role, key = parts
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError(f"key entry {number} is shorter than {MIN_KEY_LENGTH} characters")
        if _digest(key) in clients:
            raise ValueError(f"key entry {number} repeats an earlier key")
        clients[_digest(key)] = Client(name, role)
    return clients


def find_client(clients: dict[bytes, Client], key: str | None) -> Client | None:
    if not key:
        return None
    given = _digest(key)
    # compare_digest takes the same time whether or not the start matches.
    return next((c for stored, c in clients.items() if hmac.compare_digest(stored, given)), None)


class RateLimiter:
    """At most `limit` requests per client in any 60 seconds. Counts live in this process only."""

    def __init__(self, limit: int, clock: Callable[[], float] = monotonic) -> None:
        self._limit = limit  # 0 turns limiting off
        self._clock = clock
        self._seen: dict[str, deque[float]] = {}
        self._lock = Lock()

    def wait_seconds(self, name: str) -> int:
        """0 means go ahead (and counts the request); otherwise seconds to wait."""
        if self._limit <= 0:
            return 0
        with self._lock:
            now = self._clock()
            recent = self._seen.setdefault(name, deque())
            while recent and now - recent[0] >= 60:
                recent.popleft()
            if len(recent) >= self._limit:
                return max(1, ceil(60 - (now - recent[0])))
            recent.append(now)
            return 0
