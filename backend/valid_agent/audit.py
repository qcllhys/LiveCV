"""Bounded, batched audit writer kept off the Agent inference path."""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any

from .store import SQLiteStore


@dataclass(slots=True)
class _Barrier:
    done: threading.Event


class _Stop:
    pass


class AsyncAuditWriter:
    def __init__(
        self,
        store: SQLiteStore,
        *,
        batch_size: int = 64,
        flush_interval_ms: int = 25,
        queue_size: int = 4096,
    ) -> None:
        self.store = store
        self.batch_size = max(1, batch_size)
        self.flush_interval = max(1, flush_interval_ms) / 1000
        self.queue: queue.Queue[dict[str, Any] | _Barrier | _Stop] = queue.Queue(queue_size)
        self._thread = threading.Thread(
            target=self._run,
            name="valid-audit-writer",
            daemon=True,
        )
        self._closed = False
        self._stats_lock = threading.Lock()
        self._queued = 0
        self._sync_fallback = 0
        self._thread.start()

    def submit(self, event: dict[str, Any], *, durable: bool = False) -> None:
        if self._closed:
            raise RuntimeError("audit writer is closed")
        if durable:
            self.store.append_audit_events([event])
            return
        try:
            self.queue.put_nowait(event)
            with self._stats_lock:
                self._queued += 1
        except queue.Full:
            # Accountability must not silently disappear under load. A full
            # queue therefore falls back to a synchronous local append.
            self.store.append_audit_events([event])
            with self._stats_lock:
                self._sync_fallback += 1

    def flush(self, timeout: float = 5.0) -> None:
        if self._closed:
            return
        barrier = _Barrier(threading.Event())
        self.queue.put(barrier, timeout=timeout)
        if not barrier.done.wait(timeout):
            raise TimeoutError("timed out while flushing the audit queue")

    def close(self, timeout: float = 5.0) -> None:
        if self._closed:
            return
        self.flush(timeout)
        self.queue.put(_Stop(), timeout=timeout)
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise TimeoutError("audit writer did not stop")
        self._closed = True

    def stats(self) -> dict[str, int]:
        with self._stats_lock:
            return {
                "queued": self._queued,
                "sync_fallback": self._sync_fallback,
                "queue_depth": self.queue.qsize(),
            }

    def _run(self) -> None:
        batch: list[dict[str, Any]] = []
        while True:
            try:
                item = self.queue.get(timeout=self.flush_interval)
            except queue.Empty:
                if batch:
                    self.store.append_audit_events(batch)
                    batch = []
                continue

            if isinstance(item, dict):
                batch.append(item)
                if len(batch) >= self.batch_size:
                    self.store.append_audit_events(batch)
                    batch = []
                continue

            if batch:
                self.store.append_audit_events(batch)
                batch = []
            if isinstance(item, _Barrier):
                item.done.set()
                continue
            if isinstance(item, _Stop):
                return

    def __enter__(self) -> AsyncAuditWriter:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
