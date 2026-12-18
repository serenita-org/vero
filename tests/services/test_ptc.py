import asyncio
from unittest.mock import AsyncMock, Mock

import msgspec
import pytest

from providers import BeaconChain, Vero
from schemas import SchemaBeaconAPI
from schemas.beacon_api import ValidatorStatus
from schemas.shared import Fork
from schemas.validator import ValidatorIndexPubkey
from services import PtcService
from spec import preset_types


async def test_update_duties(ptc_service: PtcService) -> None:
    # This test just checks that no exception is thrown
    assert len(ptc_service.ptc_duties) == 0
    await ptc_service._update_duties()
    assert len(ptc_service.ptc_duties) > 0


@pytest.mark.parametrize(
    "fork",
    [
        pytest.param(Fork.ELECTRA, id="Electra"),
        pytest.param(Fork.FULU, id="Fulu"),
        pytest.param(Fork.GLOAS, id="Gloas"),
    ],
    indirect=True,
)
@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_attest_if_not_yet_attested(
    ptc_service: PtcService,
    beacon_chain: BeaconChain,
    validators: list[ValidatorIndexPubkey],
    fork: Fork,
    enable_keymanager_api: bool,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Populate the service with a PTC duty
    duty_slot = beacon_chain.current_slot + 1
    duty_epoch = duty_slot // beacon_chain.SLOTS_PER_EPOCH

    first_active_validator = next(
        v for v in validators if v.status == ValidatorStatus.ACTIVE_ONGOING
    )
    ptc_service.ptc_duties[duty_epoch] = {
        duty_slot: {
            SchemaBeaconAPI.PtcDuty(
                pubkey=first_active_validator.pubkey,
                validator_index=str(first_active_validator.index),
                slot=str(duty_slot),
            )
        }
    }

    ptc_service._last_slot_duty_started_for = 0
    ptc_service._last_slot_duty_completed_for = 0

    atts_published_before = vero.metrics.vc_published_ptc_attestations_c._value.get()

    # Wait for slot to start
    await asyncio.sleep(max(0.0, -beacon_chain.time_since_slot_start(duty_slot)))
    await ptc_service.attest_if_not_yet_attested(slot=duty_slot)

    assert any("Published PTC attestations" in m for m in caplog.messages)
    assert (
        vero.metrics.vc_published_ptc_attestations_c._value.get()
        == atts_published_before + 1
    )
    assert ptc_service._last_slot_duty_started_for == duty_slot
    assert ptc_service._last_slot_duty_completed_for == duty_slot


@pytest.mark.parametrize(
    argnames="slot_offset",
    argvalues=[pytest.param(10, id="future slot"), pytest.param(-10, id="past slot")],
)
async def test_attest_to_invalid_slot(
    slot_offset: int,
    ptc_service: PtcService,
    beacon_chain: BeaconChain,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    atts_published_before = vero.metrics.vc_published_ptc_attestations_c._value.get()
    with pytest.raises(RuntimeError, match="Invalid slot for PTC attestation: "):
        await ptc_service.attest_if_not_yet_attested(
            slot=beacon_chain.current_slot + slot_offset
        )

    assert (
        vero.metrics.vc_published_ptc_attestations_c._value.get()
        == atts_published_before
    )


@pytest.mark.parametrize(
    "response",
    [
        "ready",
        "payload_missing",
        "blobs_missing",
        "other_root",
        "empty",
        "error",
        "slow",
    ],
)
async def test_payload_available_event(
    ptc_service: PtcService,
    validators: list[ValidatorIndexPubkey],
    monkeypatch: pytest.MonkeyPatch,
    response: str,
) -> None:
    chain = ptc_service.beacon_chain
    slot = chain.current_slot
    monkeypatch.setattr(BeaconChain, "current_slot", slot)
    validator = next(
        v for v in validators if v.status == ValidatorStatus.ACTIVE_ONGOING
    )
    ptc_service.ptc_duties[slot // chain.SLOTS_PER_EPOCH] = {
        slot: {
            SchemaBeaconAPI.PtcDuty(
                pubkey=validator.pubkey,
                validator_index=str(validator.index),
                slot=str(slot),
            )
        }
    }
    scheduler = Mock()
    monkeypatch.setattr(ptc_service, "scheduler", scheduler)
    await ptc_service.on_new_slot(slot, is_new_epoch=False)
    job = scheduler.add_job.call_args.kwargs
    root = "0x" + "12" * 32
    event = SchemaBeaconAPI.ExecutionPayloadAvailableEvent(
        slot=str(slot), block_root=root
    )
    codec = preset_types(Fork.GLOAS).payload_attestation_data
    data = dict(
        slot=str(slot),
        beacon_block_root=root,
        payload_present=False,
        blob_data_available=False,
    )
    final = codec.from_json(msgspec.json.encode(data))
    data.update(
        beacon_block_root="0x" + "34" * 32 if response == "other_root" else root,
        payload_present=response != "payload_missing",
        blob_data_available=response != "blobs_missing",
    )
    early = codec.from_json(msgspec.json.encode(data))
    node = Mock()
    multi = ptc_service.multi_beacon_node
    publish = AsyncMock()
    monkeypatch.setattr(multi, "publish_payload_attestation_messages", publish)

    async def produce(slot: int, beacon_node: object = None) -> object:
        if beacon_node is None:
            return final
        assert beacon_node is node
        if response == "slow":
            await job["func"](**job["kwargs"])
        if response == "error":
            raise TimeoutError
        return None if response == "empty" else early

    fetch = AsyncMock(side_effect=produce)
    monkeypatch.setattr(multi, "produce_payload_attestation_data", fetch)
    handle = ptc_service.handle_execution_payload_available_event
    if response == "error":
        with pytest.raises(TimeoutError):
            await handle(event, node)
    else:
        await handle(event, node)

    if response == "ready":
        scheduler.remove_job.assert_called_once_with(job_id=job["id"])
        fetch.assert_awaited_once_with(slot=slot, beacon_node=node)
    else:
        scheduler.remove_job.assert_not_called()
        if response != "slow":
            publish.assert_not_awaited()
            assert ptc_service.has_duty_for_slot(slot)
            await job["func"](**job["kwargs"])
        assert fetch.await_count == 2
        fetch.assert_awaited_with(slot=slot)

    publish.assert_awaited_once()
    assert publish.await_args is not None
    (message,) = publish.await_args.kwargs["messages"]
    assert (
        message.to_obj()["data"] == (early if response == "ready" else final).to_obj()
    )
