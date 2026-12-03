from collections import deque
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class Usage:
    provider: str
    model: str
    input_tokens: int
    output_tokens: int


class UsageTracker:
    def __init__(self) -> None:
        self._events: deque[Usage] = deque(maxlen=1000)
        self._lock = Lock()

    def record(self, event: Usage) -> None:
        with self._lock:
            self._events.append(event)

    def snapshot(self) -> tuple[Usage, ...]:
        with self._lock:
            return tuple(self._events)
