"""Everything Straycat is downloading, for the download manager. Safe to call from any thread."""

import os
import threading
from urllib.parse import unquote, urlparse

FINISHED_KEPT = 30

_lock = threading.Lock()
_entries: list = []


class Task:
    """A download, or a longer job made of one, listed in the download manager."""

    def __init__(self, name: str, cancel=None) -> None:
        self.name = name
        self.status = ""
        self.fraction: float | None = None
        self.finished = False
        self._cancel = cancel

    @property
    def can_cancel(self) -> bool:
        return bool(self._cancel) and not self.finished

    def cancel(self) -> None:
        if self.can_cancel:
            self._cancel()

    def update(self, status: str, fraction: float | None = None) -> None:
        self.status = status
        self.fraction = fraction

    def finish(self, status: str) -> None:
        self.status = status
        self.fraction = None
        self.finished = True

    def poll(self) -> None:
        """Refreshes the fields from whatever this task is watching."""


class _DownloaderTask(Task):
    def __init__(self, downloader) -> None:
        name = unquote(os.path.basename(urlparse(downloader.url).path)) or os.path.basename(downloader.dest)
        super().__init__(name, cancel=downloader.cancel)
        self.downloader = downloader

    def poll(self) -> None:
        if self.finished:
            return
        downloader = self.downloader
        if downloader.state == downloader.COMPLETED:
            self.finish("Completed")
        elif downloader.state == downloader.CANCELLED:
            self.finish("Cancelled")
        elif downloader.state == downloader.ERROR:
            self.finish("Failed")
        else:
            done, total = downloader.downloaded_size, downloader.full_size
            self.update(describe_bytes(done, total), min(done / total, 1.0) if total else None)


def describe_bytes(done: int, total: int) -> str:
    if total:
        return "%d / %d MB" % (done // 10**6, total // 10**6)
    return "%d MB" % (done // 10**6)


def add(task: Task) -> Task:
    with _lock:
        _entries.append(task)
        finished = [t for t in _entries if t.finished]
        for old in finished[: max(len(finished) - FINISHED_KEPT, 0)]:
            _entries.remove(old)
    return task


def track(downloader) -> None:
    """Lists a Lutris downloader; a retried one keeps its single row."""
    with _lock:
        for task in _entries:
            if getattr(task, "downloader", None) is downloader:
                task.finished = False
                return
    add(_DownloaderTask(downloader))


def get_tasks() -> list:
    """Running tasks first, then the finished ones, newest first."""
    with _lock:
        tasks = list(_entries)
    for task in tasks:
        task.poll()
    return sorted(reversed(tasks), key=lambda t: t.finished)


def has_active() -> bool:
    return any(not t.finished for t in get_tasks())


def clear_finished() -> None:
    with _lock:
        _entries[:] = [t for t in _entries if not t.finished]
