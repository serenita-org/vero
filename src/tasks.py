import asyncio
import inspect
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any

from observability import ErrorType, HandledRuntimeError, Metrics


class TaskManager:
    def __init__(self, shutdown_event: asyncio.Event, metrics: Metrics) -> None:
        self.logger = logging.getLogger(self.__class__.__name__)
        self.metrics = metrics

        self.shutdown_event = shutdown_event

        # asyncio tasks - we store references to them here to prevent them
        #  from being garbage collected
        self._tasks: set[asyncio.Task[Any]] = set()

        self._scheduled: dict[str, asyncio.TimerHandle] = {}
        self._running: set[str] = set()

    def schedule_at[**P](
        self,
        timestamp: float,
        job_id: str,
        callback: Callable[P, Coroutine[Any, Any, None]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """Run once at a Unix timestamp."""
        self._schedule(timestamp, None, job_id, callback, *args, **kwargs)

    def schedule_periodic[**P](
        self,
        interval: float,
        job_id: str,
        callback: Callable[P, Coroutine[Any, Any, None]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """Run immediately and then every interval seconds."""
        if interval <= 0:
            raise ValueError("interval must be positive")
        self._schedule(time.time(), interval, job_id, callback, *args, **kwargs)

    def _schedule[**P](
        self,
        timestamp: float,
        interval: float | None,
        job_id: str,
        callback: Callable[P, Coroutine[Any, Any, None]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """Replace a pending timer. Skip a run if its previous invocation is still active."""
        if self.shutdown_event.is_set():
            self.logger.debug("Not scheduling job %s, shutting down", job_id)
            return
        # Catch missing callback arguments before replacing a pending duty.
        inspect.signature(callback).bind(*args, **kwargs)

        async def run() -> None:
            self.logger.debug("Starting job %s", job_id)
            await callback(*args, **kwargs)
            self.logger.debug("Completed job %s", job_id)

        def start() -> None:
            del self._scheduled[job_id]
            if self.shutdown_event.is_set():
                self.logger.debug("Skipping job %s, shutting down", job_id)
                return
            # asyncio timers may fire up to one clock resolution early,
            # or the wall clock may have moved backwards.
            elapsed = time.time() - timestamp
            if elapsed < 0:
                self._schedule(timestamp, interval, job_id, callback, *args, **kwargs)
                return
            if interval is not None:
                # Keep the original cadence, skipping missed ticks after a stall.
                next_run = timestamp + (elapsed // interval + 1) * interval
                self._schedule(next_run, interval, job_id, callback, *args, **kwargs)

            if job_id in self._running:
                self.logger.warning("Skipping job %s, already running", job_id)
                return

            self._running.add(job_id)
            task = asyncio.create_task(run(), name=job_id)
            task.add_done_callback(lambda _: self._running.remove(job_id))
            self.add_existing_task(task)

        self.cancel_scheduled(job_id)
        self._scheduled[job_id] = asyncio.get_running_loop().call_later(
            timestamp - time.time(), start
        )
        self.logger.debug("Scheduled job %s at %.6f", job_id, timestamp)

    def cancel_scheduled(self, job_id: str) -> None:
        if handle := self._scheduled.pop(job_id, None):
            handle.cancel()
            self.logger.debug("Cancelled pending job %s", job_id)

    def _log_task_exception(self, task: asyncio.Task[Any]) -> None:
        try:
            # Re-raise the exception to get a nice traceback
            task.result()
        except HandledRuntimeError:
            # These errors have already been fully handled elsewhere,
            # and we don't want to log anything else or count these
            # exceptions towards `ErrorType.OTHER` in the errors metric.
            pass
        except Exception as e:
            self.logger.exception(
                f"Task {task} failed with exception {e!r}",
            )
            self.metrics.errors_c.labels(error_type=ErrorType.OTHER.value).inc()

    def _task_done_callback(self, task: asyncio.Task[Any]) -> None:
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            self.logger.debug("Cancelled task %s", task.get_name())
            if not self.shutdown_event.is_set():
                # Log cancellations as errors only if we're not shutting down
                self.logger.exception(
                    f"Task {task} was cancelled",
                )
                self.metrics.errors_c.labels(error_type=ErrorType.OTHER.value).inc()
        else:
            if exc is not None:
                self._log_task_exception(task)
        finally:
            # Remove the task from the set once it's done
            self._tasks.discard(task)

    def create_task(
        self,
        coro: Coroutine[Any, Any, None],
        delay: float = 0.0,
        name: str | None = None,
    ) -> None:
        """Create and track a task from the given coroutine."""

        if self.shutdown_event.is_set():
            self.logger.debug(f"Not creating task {name=}, shutting down...")
            coro.close()
            return

        async def _delayed_coro() -> None:
            try:
                if delay > 0:
                    await asyncio.sleep(delay)
                await coro
            except asyncio.CancelledError:
                coro.close()
                raise

        task: asyncio.Task[None] = asyncio.create_task(_delayed_coro(), name=name)
        self.add_existing_task(task=task)

    def add_existing_task(
        self,
        task: asyncio.Task[Any],
    ) -> None:
        """Track an existing task, ensuring it is not garbage collected."""
        if self.shutdown_event.is_set():
            self.logger.debug(f"Cancelling task {task}, shutting down...")
            task.cancel()
            return

        task.add_done_callback(self._task_done_callback)
        self._tasks.add(task)

    def cancel_all(self) -> None:
        for job_id in list(self._scheduled):
            self.cancel_scheduled(job_id)
        for task in self._tasks:
            task.cancel()
