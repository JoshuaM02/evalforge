"""Minimal Prometheus text-format metrics with zero dependencies."""

from __future__ import annotations

import threading
from collections import defaultdict

_Key = tuple[str, tuple[tuple[str, str], ...]]


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class Metrics:
    def __init__(self) -> None:
        self._values: defaultdict[_Key, float] = defaultdict(float)
        self._lock = threading.Lock()

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            self._values[key] += value

    def get(self, name: str, **labels: str) -> float:
        with self._lock:
            return self._values.get((name, tuple(sorted(labels.items()))), 0.0)

    def render(self, gauges: dict[str, float] | None = None) -> str:
        lines: list[str] = []
        with self._lock:
            items = sorted(self._values.items())
        for (name, labels), value in items:
            label_str = ",".join(f'{k}="{_escape(v)}"' for k, v in labels)
            lines.append(f"evalforge_{name}{{{label_str}}} {value}" if label_str
                         else f"evalforge_{name} {value}")  # fmt: skip
        for name, value in sorted((gauges or {}).items()):
            lines.append(f"evalforge_{name} {value}")
        return "\n".join(lines) + "\n"
