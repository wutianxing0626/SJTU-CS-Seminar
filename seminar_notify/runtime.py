from __future__ import annotations

import fcntl
import threading
from pathlib import Path


class LockBusy(RuntimeError):
    pass


class RunLock:
    """Mutual exclusion for HTTP-triggered, scheduled, and CLI runs."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._thread_lock = threading.Lock()
        self._file = None

    def __enter__(self) -> "RunLock":
        if not self._thread_lock.acquire(blocking=False):
            raise LockBusy("已有扫描任务正在运行")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("a+")
        try:
            fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._file.close()
            self._file = None
            self._thread_lock.release()
            raise LockBusy("已有扫描任务正在运行") from exc
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._file is not None:
            fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
            self._file.close()
            self._file = None
        self._thread_lock.release()
