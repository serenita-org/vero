import asyncio
import os

import msgspec
import pytest
from aiointercept import aiointercept

from providers import BeaconChain, Vero
from schemas import SchemaBeaconAPI
from schemas.validator import ValidatorIndexPubkey
from services import SyncCommitteeService


@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_update_duties(
    sync_committee_service: SyncCommitteeService, enable_keymanager_api: bool
) -> None:
    # This test just checks that no exception is thrown
    assert len(sync_committee_service.sync_duties) == 0
    await sync_committee_service._update_duties()
    assert len(sync_committee_service.sync_duties) > 0


@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_produce_sync_message(
    sync_committee_service: SyncCommitteeService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    enable_keymanager_api: bool,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Populate the service with a sync duty
    duty_slot = beacon_chain.current_slot

    # See https://github.com/ethereum/consensus-specs/blob/dev/specs/altair/validator.md#sync-committee
    sync_period = sync_committee_service.sync_period_for_duty(duty_slot)

    sync_committee_service.sync_duties[sync_period] = [
        SchemaBeaconAPI.SyncDuty(
            pubkey=random_active_validator.pubkey,
            validator_index=str(random_active_validator.index),
            validator_sync_committee_indices=["1", "3"],
        ),
    ]
    sync_committee_service._last_slot_duty_started_for = 0
    sync_committee_service._last_slot_duty_completed_for = 0

    sync_messages_published_before = (
        vero.metrics.vc_published_sync_committee_messages_c._value.get()
    )
    await sync_committee_service.produce_sync_message(duty_slot=duty_slot)

    assert any("Published sync committee messages" in m for m in caplog.messages)
    assert (
        vero.metrics.vc_published_sync_committee_messages_c._value.get()
        == sync_messages_published_before + 1
    )
    assert sync_committee_service._last_slot_duty_started_for == duty_slot
    assert sync_committee_service._last_slot_duty_completed_for == duty_slot


@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_aggregate_sync_messages(
    sync_committee_service: SyncCommitteeService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    enable_keymanager_api: bool,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Populate the service with a sync contribution duty
    duty_slot = beacon_chain.current_slot

    duties_with_proofs = [
        SchemaBeaconAPI.SyncDutyWithSelectionProofs(
            pubkey=random_active_validator.pubkey,
            validator_index=str(random_active_validator.index),
            validator_sync_committee_indices=["1", "3"],
            selection_proofs=[
                SchemaBeaconAPI.SyncDutySubCommitteeSelectionProof(
                    slot=duty_slot + 1,
                    subcommittee_index=subcommittee_index,
                    is_aggregator=True,
                    selection_proof=os.urandom(96),
                )
                for subcommittee_index in range(5)
            ],
        ),
    ]

    contributions_produced_before = (
        vero.metrics.vc_published_sync_committee_contributions_c._value.get()
    )
    await sync_committee_service.aggregate_sync_messages(
        duty_slot=duty_slot,
        beacon_block_root="0x" + os.urandom(32).hex(),
        duties_with_proofs=duties_with_proofs,
    )

    assert any(
        "Published sync committee contribution and proofs" in m for m in caplog.messages
    )
    assert (
        vero.metrics.vc_published_sync_committee_contributions_c._value.get()
        > contributions_produced_before
    )


def _duty_requests(node: aiointercept) -> list[tuple[int, list[str]]]:
    return [
        (int(url.name), msgspec.json.decode(request.captured_body, type=list[str]))
        for (method, url), request in node.ordered_requests
        if method == "POST"
        and url.path.startswith("/eth/v1/validator/duties/sync/")
        and request.captured_body is not None
    ]


def _subscriptions(
    node: aiointercept,
) -> list[list[SchemaBeaconAPI.SubscribeToSyncCommitteeSubnetRequestBody]]:
    return [
        msgspec.json.decode(
            request.captured_body,
            type=list[SchemaBeaconAPI.SubscribeToSyncCommitteeSubnetRequestBody],
        )
        for (method, url), request in node.ordered_requests
        if method == "POST"
        and url.path == "/eth/v1/validator/sync_committee_subscriptions"
        and request.captured_body is not None
    ]


async def test_sync_period_transition(
    sync_committee_service: SyncCommitteeService,
    beacon_node_mocks: list[aiointercept],
    sync_duties_response: dict[int, SchemaBeaconAPI.GetSyncDutiesResponse],
    random_active_validator: ValidatorIndexPubkey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = sync_committee_service
    [node] = beacon_node_mocks
    period = service._epochs_per_sync_committee_period
    boundary = period * service.beacon_chain.SLOTS_PER_EPOCH
    duty = SchemaBeaconAPI.SyncDuty(
        pubkey=random_active_validator.pubkey,
        validator_index=str(random_active_validator.index),
        validator_sync_committee_indices=["0", "2"],
    )
    empty = SchemaBeaconAPI.GetSyncDutiesResponse(execution_optimistic=False, data=[])
    assigned = SchemaBeaconAPI.GetSyncDutiesResponse(
        execution_optimistic=False, data=[duty]
    )
    sync_duties_response.update({0: empty, period: assigned, 2 * period: empty})

    async def update(epoch: int) -> None:
        monkeypatch.setattr(BeaconChain, "current_epoch", property(lambda _: epoch))
        existing = service.task_manager._tasks.copy()
        await service._update_duties()
        await asyncio.gather(*(service.task_manager._tasks - existing))

    # A stale cached assignment must be replaced even by an empty response.
    service.sync_duties[0] = [duty]
    await update(0)
    await update(period - 3)
    assert [e for e, _ in _duty_requests(node)] == [0]
    assert not _subscriptions(node)

    await update(period - 2)
    assert [e for e, _ in _duty_requests(node)] == [0, period]
    assert not service.has_duty_for_slot(boundary - 2)
    assert service.has_duty_for_slot(boundary - 1)
    assert service.has_duty_for_slot(boundary)
    assert not service.has_duty_for_slot(2 * boundary - 1)

    expected = SchemaBeaconAPI.SubscribeToSyncCommitteeSubnetRequestBody(
        validator_index=duty.validator_index,
        sync_committee_indices=["0", "2"],
        until_epoch=str(2 * period),
    )
    assert _subscriptions(node) == [[expected]]
    await update(period - 1)
    await update(period)
    assert service.sync_duties == {1: [duty]}
    assert _subscriptions(node) == [[expected]] * 3
    assert [e for e, _ in _duty_requests(node)] == [0, period]

    # Empty assignments are also reused at rollover.
    await update(2 * period - 2)
    await update(2 * period)
    assert service.sync_duties == {2: []}
    assert [e for e, _ in _duty_requests(node)] == [0, period, 2 * period]


async def test_sync_duty_refresh(
    sync_committee_service: SyncCommitteeService,
    beacon_node_mocks: list[aiointercept],
    sync_duties_response: dict[int, SchemaBeaconAPI.GetSyncDutiesResponse],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = sync_committee_service
    [node] = beacon_node_mocks
    period = service._epochs_per_sync_committee_period
    epoch = period - 1  # Start inside the lookahead window.
    monkeypatch.setattr(BeaconChain, "current_epoch", property(lambda _: epoch))
    empty = SchemaBeaconAPI.GetSyncDutiesResponse(execution_optimistic=False, data=[])
    sync_duties_response[epoch] = empty
    sync_duties_response[period] = SchemaBeaconAPI.GetSyncDutiesResponse(
        execution_optimistic=True, data=[]
    )
    with pytest.raises(ValueError, match="Execution optimistic"):
        await service._update_duties()
    sync_duties_response[period] = empty
    await service._update_duties()
    requests = _duty_requests(node)
    assert [e for e, _ in requests] == [epoch, period, period]
    assert requests[1] == requests[2]

    existing = service.task_manager._tasks.copy()
    await service.handle_reorg_event(
        SchemaBeaconAPI.ChainReorgEvent(
            slot="1", depth="1", old_head_block="a", new_head_block="b"
        )
    )
    await asyncio.gather(*(service.task_manager._tasks - existing))
    after_reorg = _duty_requests(node)
    assert after_reorg == requests + requests[:2]

    # Exited validators can still be scheduled for sync duties.
    tracker = service.validator_status_tracker_service
    tracker.exited_validators.append(
        ValidatorIndexPubkey(
            index=99,
            pubkey="0x" + "ab" * 48,
            status=SchemaBeaconAPI.ValidatorStatus.EXITED_UNSLASHED,
        )
    )
    await service._update_duties()
    indices = [*requests[0][1], "99"]
    assert _duty_requests(node) == [*after_reorg, (epoch, indices), (period, indices)]
