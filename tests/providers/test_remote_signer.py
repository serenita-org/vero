import asyncio
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import pytest
from aiointercept import CallbackResult, aiointercept
from yarl import URL

from args import Timeouts
from providers import RemoteSigner, Vero
from schemas import SchemaRemoteSigner


async def test_remote_signer_timeouts(vero: Vero) -> None:
    timeouts = Timeouts(
        remote_signer_low_priority_ms=7500, remote_signer_high_priority_ms=2400
    )
    async with RemoteSigner(
        url="http://localhost:9000",
        vero=vero,
        process_pool_executor=None,
        timeouts=timeouts,
    ) as signer:
        assert signer.low_priority_client_session is not None
        assert signer.high_priority_client_session is not None
        assert signer.low_priority_client_session.timeout.total == 7.5
        assert signer.high_priority_client_session.timeout.total == 2.4


async def test_remote_signer_healthcheck_not_supported(
    vero: Vero, remote_signer_mock: aiointercept, caplog: pytest.LogCaptureFixture
) -> None:
    signer_url = remote_signer_mock.server_url
    remote_signer_mock.get(f"{signer_url}/healthcheck", status=404)
    async with RemoteSigner(
        url=signer_url,
        vero=vero,
        process_pool_executor=None,
        timeouts=vero.cli_args.timeouts,
    ) as signer:
        assert len(vero.task_manager._tasks) == 1
        poll_health_task = next(t for t in vero.task_manager._tasks)
        assert poll_health_task.get_name() == f"remote-signer-poll-health-{signer_url}"
        assert not poll_health_task.done()

        # Wait for the polling task to process the HTTP response and exit.
        await asyncio.wait_for(poll_health_task, timeout=0.5)

        # The endpoint returning 404 should disable the task
        assert any(
            f"Healthcheck endpoint returned 404 status code - disabling healthcheck polling for {signer.netloc}"
            in m
            for m in caplog.messages
        )

        # The task should no longer run
        assert len(vero.task_manager._tasks) == 0
        assert poll_health_task.done()


async def test_sign_in_batches_preserves_signature_associations(
    process_pool_executor: ProcessPoolExecutor,
    remote_signer_mock: aiointercept,
) -> None:
    fork_info = SchemaRemoteSigner.ForkInfo(
        fork=SchemaRemoteSigner.Fork("0x05000000", "0x06000000", "0"),
        genesis_validators_root="0x" + "00" * 32,
    )
    messages = [
        SchemaRemoteSigner.AggregationSlotSignableMessage(
            fork_info=fork_info, aggregation_slot=SchemaRemoteSigner.Slot(slot)
        )
        for slot in ("1", "2", "3")
    ]
    identifiers = ["alice", "bob", "carol"]
    second_response = asyncio.Event()

    async def sign(url: URL, **kwargs: Any) -> CallbackResult:
        slot = kwargs["json"]["aggregation_slot"]["slot"]
        # Bob responds before Alice. Carol is alone in the final batch.
        if slot == "1":
            await asyncio.wait_for(second_response.wait(), timeout=5)
        elif slot == "2":
            second_response.set()
        return CallbackResult(body=f"{url.name}-slot-{slot}")

    signer_url = remote_signer_mock.server_url
    for identifier in identifiers:
        remote_signer_mock.post(
            f"{signer_url}/api/v1/eth2/sign/{identifier}", callback=sign
        )

    signer = RemoteSigner(
        url=signer_url,
        vero=None,
        process_pool_executor=process_pool_executor,
        timeouts=Timeouts(),
    )
    results = await signer.sign_in_batches(messages, identifiers, batch_size=2)

    assert results == [
        (messages[0], "alice-slot-1", "alice"),
        (messages[1], "bob-slot-2", "bob"),
        (messages[2], "carol-slot-3", "carol"),
    ]
