"""SessionStore: what the server remembers about each browser, kept in memory and never sent to the browser.

Layer 1 (common). The browser only holds an opaque, random id in an ``HttpOnly`` cookie; an OAuth token stays here.
"""

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable


class SessionStore:
    """Sessions by id, each expiring ``ttl`` seconds after its last use. Thread-safe."""

    def __init__(self, ttl: float, max_sessions: int, clock: Callable[[], float] = time.monotonic) -> None:
        """Start empty.

        Args:
            ttl (float): Seconds a session lives without being used.
            max_sessions (int): Most sessions kept: past it the least recently used is dropped.
            clock (Callable[[], float]): Seconds now (tests give their own).
        """
        self.ttl = ttl
        self.max_sessions = max_sessions
        self.clock = clock
        self.lock = threading.Lock()
        # ponytail: in memory, so a restart logs everyone out and two Web servers need sticky sessions
        self.sessions: OrderedDict[str, tuple[float, dict[str, str]]] = OrderedDict()

    def create(self) -> str:
        """Make a new empty session and return its id (long and random, so it cannot be guessed)."""
        session_id = secrets.token_urlsafe(32)
        with self.lock:
            self.drop_expired()
            self.sessions[session_id] = (self.clock() + self.ttl, {})
            while len(self.sessions) > self.max_sessions:
                self.sessions.popitem(last=False)
        return session_id

    def get(self, session_id: str | None) -> dict[str, str] | None:
        """Return a session's data (and keep the session alive), or None if there is none or it expired."""
        if session_id is None:
            return None
        with self.lock:
            entry = self.sessions.get(session_id)
            if entry is None:
                return None
            if entry[0] <= self.clock():
                del self.sessions[session_id]
                return None
            self.sessions[session_id] = (self.clock() + self.ttl, entry[1])
            self.sessions.move_to_end(session_id)
            return entry[1]

    def delete(self, session_id: str) -> None:
        """Forget a session."""
        with self.lock:
            self.sessions.pop(session_id, None)

    def count(self) -> int:
        """Return how many sessions are kept."""
        with self.lock:
            return len(self.sessions)

    def drop_expired(self) -> None:
        """Forget the sessions that expired. Call with the lock held."""
        now = self.clock()
        expired = []
        for session_id, (until, _) in self.sessions.items():
            if until <= now:
                expired.append(session_id)
        for session_id in expired:
            del self.sessions[session_id]
