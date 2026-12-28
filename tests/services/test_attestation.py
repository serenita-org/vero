import asyncio
import os
from unittest.mock import AsyncMock

import pytest

from providers import BeaconChain, Vero
from schemas import SchemaBeaconAPI
from schemas.beacon_api import ValidatorStatus
from schemas.shared import Fork
from schemas.validator import ValidatorIndexPubkey
from services import AttestationService
from tests.ssz_objects import make_attestation_data


def _base_attester_duty(
    validator: ValidatorIndexPubkey,
    slot: int,
    committee_index: int = 14,
) -> SchemaBeaconAPI.AttesterDuty:
    return SchemaBeaconAPI.AttesterDuty(
        pubkey=validator.pubkey,
        validator_index=str(validator.index),
        committee_index=str(committee_index),
        committee_length=str(16),
        committees_at_slot=str(20),
        validator_committee_index=str(9),
        slot=str(slot),
    )


def _attester_duty_with_proof(
    validator: ValidatorIndexPubkey,
    slot: int,
    committee_index: int = 14,
) -> SchemaBeaconAPI.AttesterDutyWithSelectionProof:
    duty = _base_attester_duty(validator, slot, committee_index)

    return SchemaBeaconAPI.AttesterDutyWithSelectionProof.from_duty(
        duty=duty,
        is_aggregator=False,
        selection_proof=os.urandom(96),
    )


@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_update_duties(attestation_service: AttestationService) -> None:
    # This test just checks that no exception is thrown
    assert len(attestation_service.attester_duties) == 0
    await attestation_service._update_duties()
    assert len(attestation_service.attester_duties) > 0


async def test_update_duties_refreshes_due_soon_first_without_emptying_slot(
    attestation_service: AttestationService,
    beacon_chain: BeaconChain,
    validators: list[ValidatorIndexPubkey],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    duty_epoch = beacon_chain.current_epoch
    existing_slot = beacon_chain.current_slot + 1
    due_soon_slot = beacon_chain.current_slot + 2
    later_slot = beacon_chain.current_slot + 3
    active_validators = [
        v for v in validators if v.status == ValidatorStatus.ACTIVE_ONGOING
    ]
    existing_duty = _attester_duty_with_proof(active_validators[0], existing_slot)
    attestation_service.attester_duties[duty_epoch] = {existing_slot: {existing_duty}}
    attestation_service.attester_duties_dependent_roots[duty_epoch] = "0xold"

    new_due_soon = _base_attester_duty(active_validators[0], due_soon_slot)
    new_due_soon_with_proof = _attester_duty_with_proof(
        active_validators[0], due_soon_slot
    )
    new_later = _base_attester_duty(
        active_validators[1], later_slot, committee_index=15
    )
    new_later_with_proof = _attester_duty_with_proof(
        active_validators[1], later_slot, committee_index=15
    )

    due_soon_refresh_started = asyncio.Event()
    later_refresh_started = asyncio.Event()
    allow_due_soon_refresh_to_finish = asyncio.Event()
    allow_later_refresh_to_finish = asyncio.Event()

    async def mock_get_attester_duties(
        epoch: int,
        indices: set[int],
    ) -> SchemaBeaconAPI.GetAttesterDutiesResponse:
        data = [new_due_soon, new_later] if epoch == duty_epoch else []

        return SchemaBeaconAPI.GetAttesterDutiesResponse(
            dependent_root=f"0xnew-{epoch}",
            data=data,
            execution_optimistic=False,
        )

    async def mock_get_duties_with_selection_proofs(
        duties: list[SchemaBeaconAPI.AttesterDuty],
    ) -> list[SchemaBeaconAPI.AttesterDutyWithSelectionProof]:
        if duties == [new_due_soon]:
            due_soon_refresh_started.set()
            await allow_due_soon_refresh_to_finish.wait()
            return [new_due_soon_with_proof]
        if duties == [new_later]:
            later_refresh_started.set()
            await allow_later_refresh_to_finish.wait()
            return [new_later_with_proof]
        return []

    monkeypatch.setattr(
        attestation_service.multi_beacon_node,
        "get_attester_duties",
        mock_get_attester_duties,
    )
    monkeypatch.setattr(
        attestation_service,
        "_get_duties_with_selection_proofs",
        mock_get_duties_with_selection_proofs,
    )

    update_task = asyncio.create_task(attestation_service._update_duties())
    await due_soon_refresh_started.wait()

    assert attestation_service._get_duties_for_slot(existing_slot) == {existing_duty}

    allow_due_soon_refresh_to_finish.set()
    await later_refresh_started.wait()

    assert attestation_service.has_duty_for_slot(due_soon_slot)
    assert not attestation_service.has_duty_for_slot(later_slot)

    assert attestation_service._get_duties_for_slot(due_soon_slot) == {
        new_due_soon_with_proof
    }
    allow_later_refresh_to_finish.set()
    await update_task

    assert not attestation_service.has_duty_for_slot(due_soon_slot)
    assert attestation_service.has_duty_for_slot(later_slot)


@pytest.mark.parametrize(
    "fork",
    [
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
    attestation_service: AttestationService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    fork: Fork,
    enable_keymanager_api: bool,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Populate the service with an attester duty
    await beacon_chain.wait_for_next_slot()
    duty_slot = beacon_chain.current_slot
    duty_epoch = duty_slot // beacon_chain.SLOTS_PER_EPOCH

    attestation_service.attester_duties[duty_epoch] = {
        duty_slot: {_attester_duty_with_proof(random_active_validator, duty_slot)}
    }
    attestation_service._last_slot_duty_started_for = 0
    attestation_service._last_slot_duty_completed_for = 0

    atts_published_before = vero.metrics.vc_published_attestations_c._value.get()

    await attestation_service.attest_if_not_yet_attested(slot=duty_slot)

    assert any("Published attestations" in m for m in caplog.messages)
    assert (
        vero.metrics.vc_published_attestations_c._value.get()
        == atts_published_before + 1
    )
    assert attestation_service._last_slot_duty_started_for == duty_slot
    assert attestation_service._last_slot_duty_completed_for == duty_slot


@pytest.mark.parametrize("fork", [Fork.FULU, Fork.GLOAS], indirect=True)
@pytest.mark.parametrize("early_head", [False, True], ids=["deadline", "early-head"])
async def test_attestation_deadline(
    attestation_service: AttestationService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    vero: Vero,
    monkeypatch: pytest.MonkeyPatch,
    fork: Fork,
    early_head: bool,
) -> None:
    # Count dispatches as well as publications so the duplicate-duty guard
    # cannot hide a fallback timer that was never cancelled.
    attest = AsyncMock(wraps=attestation_service.attest_if_not_yet_attested)
    monkeypatch.setattr(attestation_service, "attest_if_not_yet_attested", attest)
    published = vero.metrics.vc_published_attestations_c._value
    before = published.get()

    await beacon_chain.wait_for_next_slot()
    slot = beacon_chain.current_slot
    epoch = beacon_chain.current_epoch
    attestation_service.attester_duties[epoch] = {
        slot: {_attester_duty_with_proof(random_active_validator, slot)}
    }
    await attestation_service.on_new_slot(slot, is_new_epoch=False)

    if early_head:
        event = SchemaBeaconAPI.HeadV2Event(
            version=beacon_chain.current_fork,
            data=SchemaBeaconAPI.HeadV2EventData(
                slot=str(slot),
                block="0x9f19cc6499596bdf19be76d80b878ee3326e68cf2ed69cbada9a1f4fe13c51b3",
                state="0xstate",
                payload_status="empty",
                epoch_transition=False,
                current_epoch_dependent_root="0xcurrent",
                next_epoch_dependent_root="0xnext",
                execution_optimistic=False,
            ),
        )
        attestation_service.attester_duties_dependent_roots.update(
            {
                epoch: event.data.current_epoch_dependent_root,
                epoch + 1: event.data.next_epoch_dependent_root,
            }
        )
        await attestation_service.handle_head_event(event, beacon_node_netloc="bn-test")
        attest.assert_awaited_once_with(slot=slot, head_event=event)
    else:
        due = (
            attestation_service._attestation_due_s_gloas
            if fork == Fork.GLOAS
            else attestation_service._attestation_due_s
        )
        await asyncio.sleep(due / 2)
        attest.assert_not_called()

    await beacon_chain.wait_for_next_slot()
    attest.assert_awaited_once()
    assert published.get() == before + 1


@pytest.mark.parametrize(
    argnames="slot_offset",
    argvalues=[pytest.param(10, id="future slot"), pytest.param(-10, id="past slot")],
)
async def test_attest_to_invalid_slot(
    slot_offset: int,
    attestation_service: AttestationService,
    beacon_chain: BeaconChain,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    atts_published_before = vero.metrics.vc_published_attestations_c._value.get()
    with pytest.raises(RuntimeError, match="Invalid slot for attestation: "):
        await attestation_service.attest_if_not_yet_attested(
            slot=beacon_chain.current_slot + slot_offset
        )

    assert (
        vero.metrics.vc_published_attestations_c._value.get() == atts_published_before
    )


@pytest.mark.parametrize(
    "fork",
    [
        pytest.param(Fork.FULU, id="Fulu"),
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
async def test_aggregate_attestations(
    attestation_service: AttestationService,
    beacon_chain: BeaconChain,
    fork: Fork,
    enable_keymanager_api: bool,
    validators: list[ValidatorIndexPubkey],
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Create an attester aggregation duty
    duty_slot = beacon_chain.current_slot

    second_active_validator = [
        v for v in validators if v.status == ValidatorStatus.ACTIVE_ONGOING
    ][1]

    slot_attester_duties = {
        SchemaBeaconAPI.AttesterDutyWithSelectionProof(
            pubkey=second_active_validator.pubkey,
            validator_index=str(second_active_validator.index),
            committee_index=str(14),
            committee_length=str(16),
            committees_at_slot=str(20),
            validator_committee_index=str(9),
            slot=str(duty_slot),
            is_aggregator=True,
            selection_proof=os.urandom(96),
        ),
    }

    att_data = make_attestation_data(
        slot=duty_slot,
        beacon_block_root="0x9f19cc6499596bdf19be76d80b878ee3326e68cf2ed69cbada9a1f4fe13c51b3",
        source={
            "epoch": "0",
            "root": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        },
        target={
            "epoch": "1",
            "root": "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        },
    )

    aggregates_produced_before = (
        vero.metrics.vc_published_aggregate_attestations_c._value.get()
    )
    await attestation_service.aggregate_attestations(
        slot=duty_slot,
        att_data=att_data,
        aggregator_duties=[d for d in slot_attester_duties if d.is_aggregator],
    )

    assert any("Published aggregate and proofs" in m for m in caplog.messages)
    assert (
        vero.metrics.vc_published_aggregate_attestations_c._value.get()
        == aggregates_produced_before + 1
    )
