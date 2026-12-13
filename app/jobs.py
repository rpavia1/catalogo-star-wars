"""Thread-safe background job runner with mutual exclusion for Google Drive batch operations."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class JobState:
    job_id: str
    kind: str
    status: str = "running"  # running | completed | failed | cancelled
    current: int = 0
    total: int = 0
    message: str = ""
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    cancel_requested: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        percent = (
            100
            if self.status == "completed"
            else (round((self.current / self.total) * 100, 1) if self.total > 0 else 0.0)
        )
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "current": self.current,
            "total": self.total,
            "percent": percent,
            "message": self.message,
            "elapsed_seconds": round(end - self.started_at, 2),
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
        }


class JobManager:
    """Runs one batch write job at a time and exposes live polling state."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._jobs: dict[str, JobState] = {}

    @property
    def write_lock(self) -> threading.Lock:
        return self._write_lock

    def has_running_job(self) -> bool:
        with self._lock:
            return any(j.status == "running" for j in self._jobs.values())

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status == "running":
                job.cancel_requested = True
                job.cancel_event.set()
                job.message = "Cancelando tras finalizar el elemento actual…"
            return job.to_dict()

    def start_job(
        self,
        kind: str,
        initial_message: str,
        worker: Callable[..., dict[str, Any]],
        *,
        supports_cancel: bool = False,
    ) -> dict[str, Any]:
        if not self._write_lock.acquire(blocking=False):
            raise RuntimeError(
                "Ya hay otra operación en lote en curso. Espera a que finalice antes de iniciar una nueva."
            )

        job_id = uuid.uuid4().hex[:12]
        job = JobState(job_id=job_id, kind=kind, message=initial_message)
        with self._lock:
            # Keep only the 20 most recent jobs in memory
            if len(self._jobs) >= 20:
                oldest_key = next(iter(self._jobs))
                if self._jobs[oldest_key].status != "running":
                    del self._jobs[oldest_key]
            self._jobs[job_id] = job

        def progress_cb(current: int, total: int, message: str) -> None:
            with self._lock:
                job.current = current
                job.total = total
                job.message = message

        def _runner() -> None:
            try:
                if supports_cancel:
                    result = worker(progress_cb, job.cancel_event)
                else:
                    result = worker(progress_cb)
                with self._lock:
                    if job.cancel_event.is_set() and result.get("cancelled"):
                        job.status = "cancelled"
                    else:
                        job.status = "completed"
                        job.current = max(job.current, job.total)
                    job.result = result
                    job.finished_at = time.monotonic()
            except Exception as exc:
                with self._lock:
                    job.status = "failed"
                    job.error = str(exc)
                    job.message = f"Error: {exc}"
                    job.finished_at = time.monotonic()
            finally:
                self._write_lock.release()

        thread = threading.Thread(target=_runner, name=f"sw-job-{kind}-{job_id}", daemon=True)
        thread.start()
        return job.to_dict()


job_manager = JobManager()
