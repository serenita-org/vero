import asyncio
import logging
import time
from unittest.mock import AsyncMock, Mock

import pytest

from tasks import TaskManager


async def test_schedule_at(caplog: pytest.LogCaptureFixture) -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    caplog.set_level(logging.DEBUG, logger="TaskManager")
    skipped, run = AsyncMock(), AsyncMock()
    deadline = time.time() + 2
    manager.schedule_at(deadline, "replace", skipped)
    manager.schedule_at(deadline, "replace", run)
    manager.schedule_at(deadline, "cancel", skipped)
    manager.cancel_scheduled("cancel")
    manager.schedule_at(deadline, "batch-1", run)
    manager.schedule_at(deadline, "batch-2", run)

    await asyncio.sleep(1)
    run.assert_not_awaited()
    await asyncio.sleep(2)
    manager.cancel_scheduled("replace")
    skipped.assert_not_called()
    assert run.await_count == 3
    assert "Scheduled job replace" in caplog.text
    assert "Cancelled pending job cancel" in caplog.messages
    assert "Starting job batch-1" in caplog.messages
    assert "Completed job batch-2" in caplog.messages


async def test_callback_arguments() -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    calls: list[tuple[int, str]] = []

    async def record(slot: int, /, *, job_id: str) -> None:
        calls.append((slot, job_id))

    manager.schedule_at(time.time() + 1, "once", record, 1, job_id="a")
    manager.schedule_periodic(2, "repeat", record, 2, job_id="b")
    await asyncio.sleep(3)
    manager.cancel_scheduled("repeat")
    assert calls == [(2, "b"), (1, "a"), (2, "b")]


async def test_invalid_callback_preserves_pending_job() -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    deadline = time.time() + 1
    valid = AsyncMock()
    manager.schedule_at(deadline, "duty", valid)

    async def missing_slot(slot: int) -> None:
        pass

    with pytest.raises(TypeError, match="slot"):
        manager.schedule_at(deadline, "duty", missing_slot)  # type: ignore[call-arg]

    await asyncio.sleep(2)
    valid.assert_awaited_once()


async def test_backward_clock_adjustment(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    callback = AsyncMock()
    wall_time = time.time
    manager.schedule_at(wall_time() + 2, "duty", callback)
    monkeypatch.setattr(time, "time", lambda: wall_time() - 2)

    await asyncio.sleep(3)
    callback.assert_not_called()
    await asyncio.sleep(2)
    callback.assert_awaited_once()


async def test_periodic_retry_and_shutdown(caplog: pytest.LogCaptureFixture) -> None:
    shutdown = asyncio.Event()
    manager = TaskManager(shutdown, Mock())
    callback = AsyncMock(side_effect=[RuntimeError, None])
    pending = AsyncMock()
    manager.schedule_at(time.time() + 4, "pending", pending)
    manager.schedule_periodic(2, "version-check", callback)
    await asyncio.sleep(1)
    callback.assert_awaited_once()
    assert any(
        "version-check" in record.message and record.exc_info
        for record in caplog.records
    )
    await asyncio.sleep(2)
    assert callback.await_count == 2

    shutdown.set()
    manager.cancel_all()
    await asyncio.sleep(2)
    pending.assert_not_called()
    assert callback.await_count == 2


async def test_overdue_and_blocked_loop() -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    overdue, stalled, cancelled = AsyncMock(), AsyncMock(), AsyncMock()
    now = time.time()
    manager.schedule_at(now - 60, "overdue", overdue)
    manager.schedule_at(now + 0.01, "stalled", stalled)
    manager.schedule_at(now + 0.01, "cancelled", cancelled)
    # Block the loop past the deadline, then cancel before dispatch.
    time.sleep(0.02)  # noqa: ASYNC251
    manager.cancel_scheduled("cancelled")
    await asyncio.sleep(1)
    overdue.assert_awaited_once()
    stalled.assert_awaited_once()
    cancelled.assert_not_called()


async def test_overlap_and_cancel_after_dispatch(
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    release = asyncio.Event()
    finished = asyncio.Event()

    async def slow() -> None:
        await release.wait()
        finished.set()

    other = AsyncMock()
    manager.schedule_at(time.time(), "duty", slow)
    await asyncio.sleep(1)
    manager.cancel_scheduled("duty")
    manager.schedule_at(time.time(), "duty", other)
    await asyncio.sleep(1)
    other.assert_not_called()
    assert "Skipping job duty, already running" in caplog.messages

    manager.schedule_at(time.time() + 2, "duty", other)
    release.set()
    await asyncio.sleep(3)
    assert finished.is_set()
    other.assert_awaited_once()


async def test_missed_intervals_are_coalesced(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = TaskManager(asyncio.Event(), Mock())
    callback = AsyncMock()
    wall_time = time.time
    manager.schedule_periodic(10, "periodic", callback)
    # Simulate missed ticks before the first timer is dispatched.
    monkeypatch.setattr(time, "time", lambda: wall_time() + 61)
    await asyncio.sleep(8)
    callback.assert_awaited_once()
    await asyncio.sleep(2)
    assert callback.await_count == 2
    manager.cancel_scheduled("periodic")
