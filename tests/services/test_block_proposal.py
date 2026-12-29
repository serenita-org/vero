import asyncio
from unittest.mock import AsyncMock

import msgspec
import pytest
from aiointercept import aiointercept

from observability import HandledRuntimeError
from providers import BeaconChain, Keymanager, Vero
from schemas import SchemaBeaconAPI
from schemas.shared import BuilderRequestAuth, Fork
from schemas.validator import ValidatorIndexPubkey
from services import BlockProposalService
from tests.ssz_objects import BYTES_PER_BLS_SIGNATURE, ZERO_ROOT, ZERO_SIGNATURE

BUILDER_URLS = ["https://builder-a.example.com#0xABcd", "https://builder-b.example.com"]


@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_update_duties(
    block_proposal_service: BlockProposalService,
    enable_keymanager_api: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # This test just checks that no exception is thrown
    assert len(block_proposal_service.proposer_duties) == 0
    await block_proposal_service._update_duties()
    assert any("Updated duties" in m for m in caplog.messages)
    assert len(block_proposal_service.proposer_duties) > 0


@pytest.mark.parametrize(
    ("beacon_node_mocks", "proposal_beacon_node_mocks", "builder_urls"),
    [
        pytest.param(2, 0, BUILDER_URLS, id="regular-beacon-nodes"),
        pytest.param(2, 2, BUILDER_URLS, id="dedicated-proposal-beacon-nodes"),
    ],
    indirect=True,
)
async def test_gloas_proposal_with_builders(
    caplog: pytest.LogCaptureFixture,
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    beacon_node_mocks: list[aiointercept],
    proposal_beacon_node_mocks: list[aiointercept],
    random_active_validator: ValidatorIndexPubkey,
    vero: Vero,
) -> None:
    slot = beacon_chain.current_slot + beacon_chain.SLOTS_PER_EPOCH
    duty = SchemaBeaconAPI.ProposerDuty(
        pubkey=random_active_validator.pubkey,
        validator_index=str(random_active_validator.index),
        slot=str(slot),
    )
    block_proposal_service.proposer_duties[slot // beacon_chain.SLOTS_PER_EPOCH] = {
        slot: {duty}
    }
    await block_proposal_service.multi_builder.cache_bid_request_auth_data(
        proposer_duty=duty,
        signature_provider=block_proposal_service.signature_provider,
        uppercase_fork=beacon_chain.current_fork.to_uppercase(),
    )

    existing_tasks = vero.task_manager._tasks.copy()
    await block_proposal_service.submit_builder_preferences()
    [submission] = vero.task_manager._tasks - existing_tasks
    prefs_submitted_message = f"Submitted builder preferences for slot {slot}"
    assert prefs_submitted_message not in caplog.messages
    await submission
    assert prefs_submitted_message in caplog.messages
    await block_proposal_service._produce_block(
        slot=slot, duty=duty, randao_reveal=ZERO_SIGNATURE
    )

    proposal_nodes = proposal_beacon_node_mocks or beacon_node_mocks
    preferences_path = "/eth/v1/validator/builder_preferences"
    produce_path = f"/eth/v4/validator/blocks/{slot}"
    for beacon_node_mock in [*beacon_node_mocks, *proposal_beacon_node_mocks]:
        preferences_requests = [
            request
            for (method, url), request in beacon_node_mock.ordered_requests
            if method == "POST" and url.path == preferences_path
        ]
        produce_requests = [
            request
            for (method, url), request in beacon_node_mock.ordered_requests
            if method == "POST" and url.path == produce_path
        ]
        expected_count = 1 if beacon_node_mock in proposal_nodes else 0
        assert len(preferences_requests) == expected_count, beacon_node_mock.server_url
        assert len(produce_requests) == expected_count, beacon_node_mock.server_url
        if expected_count == 0:
            continue

        [preferences_request] = preferences_requests
        [produce_request] = produce_requests
        assert preferences_request.captured_body is not None
        assert produce_request.captured_body is not None
        preferences = msgspec.json.decode(
            preferences_request.captured_body,
            type=list[SchemaBeaconAPI.BuilderPreferencesEntry],
        )
        config = msgspec.json.decode(
            produce_request.captured_body, type=SchemaBeaconAPI.BuilderConfig
        )

        expected_urls = [
            "https://builder-a.example.com",
            "https://builder-b.example.com",
        ]
        expected_auth_data = ["0xabcd", "0x" + b"builder-b.example.com".hex()]
        assert [entry.url for entry in preferences] == expected_urls
        assert [entry.url for entry in config.builders] == expected_urls
        assert config.min_bid == str(vero.cli_args.builder_min_bid)
        assert config.builder_boost_factor == str(vero.cli_args.builder_boost_factor)
        for preference, builder, auth_data in zip(
            preferences, config.builders, expected_auth_data, strict=True
        ):
            assert preference.proposer_pubkey == duty.pubkey
            assert preference.max_execution_payment == str(
                vero.cli_args.builder_max_execution_payment
            )
            assert preference.auth.message == BuilderRequestAuth(
                data=auth_data,
                slot=duty.slot,
            )
            assert (
                len(bytes.fromhex(preference.auth.signature.removeprefix("0x")))
                == BYTES_PER_BLS_SIGNATURE
            )
            assert builder.auth == preference.auth
            assert builder.max_execution_payment == preference.max_execution_payment
            assert builder.min_bid == config.min_bid
            assert builder.builder_boost_factor == config.builder_boost_factor


@pytest.mark.parametrize("fork", [pytest.param(Fork.FULU, id="Fulu")], indirect=True)
@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
async def test_prepare_beacon_proposer(
    block_proposal_service: BlockProposalService,
    beacon_node_mocks: list[aiointercept],
    fork: Fork,
    validators: list[ValidatorIndexPubkey],
    vero: Vero,
) -> None:
    await block_proposal_service.prepare_beacon_proposer()

    [request] = [
        request
        for (method, url), request in beacon_node_mocks[0].ordered_requests
        if method == "POST" and url.path == "/eth/v1/validator/prepare_beacon_proposer"
    ]
    assert request.captured_body is not None
    preparations = msgspec.json.decode(request.captured_body)
    assert len(preparations) == len(validators)
    expected_fee_recipients = {
        str(validator.index): vero.cli_args.fee_recipient for validator in validators
    }
    assert {
        entry["validator_index"]: entry["fee_recipient"] for entry in preparations
    } == expected_fee_recipients


@pytest.mark.parametrize("fork", [pytest.param(Fork.FULU, id="Fulu")], indirect=True)
@pytest.mark.parametrize(
    "enable_keymanager_api",
    [
        pytest.param(False, id="signature_provider: RemoteSigner"),
        pytest.param(True, id="signature_provider: Keymanager"),
    ],
    indirect=True,
)
@pytest.mark.parametrize(
    argnames="cli_args",
    argvalues=[
        pytest.param(
            {
                "use_external_builder": True,
            },
        ),
    ],
    indirect=True,
)
async def test_register_validators(
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    beacon_node_mocks: list[aiointercept],
    fork: Fork,
    random_active_validator: ValidatorIndexPubkey,
    vero: Vero,
) -> None:
    # Use the slot assigned to this validator's registration batch.
    slot = (
        beacon_chain.current_epoch * beacon_chain.SLOTS_PER_EPOCH
        + random_active_validator.index
    )
    await block_proposal_service.register_validators(current_slot=slot)

    [request] = [
        request
        for (method, url), request in beacon_node_mocks[0].ordered_requests
        if method == "POST" and url.path == "/eth/v1/validator/register_validator"
    ]
    assert request.captured_body is not None
    [registration] = msgspec.json.decode(request.captured_body)
    message = registration["message"]
    assert message["pubkey"] == random_active_validator.pubkey
    assert message["fee_recipient"] == vero.cli_args.fee_recipient
    assert message["gas_limit"] == str(vero.cli_args.gas_limit)
    assert int(message["timestamp"]) > 0
    signature = registration["signature"]
    assert signature.startswith("0x")
    assert len(bytes.fromhex(signature[2:])) == BYTES_PER_BLS_SIGNATURE


@pytest.mark.parametrize(
    "execution_payload_blinded",
    [pytest.param(False, id="Unblinded"), pytest.param(True, id="Blinded")],
    indirect=True,
)
@pytest.mark.parametrize(
    argnames="cli_args",
    argvalues=[
        pytest.param(
            {
                "force_json_wire_format": False,
            },
            id="Prefer SSZ",
        ),
        pytest.param(
            {
                "force_json_wire_format": True,
            },
            id="Force JSON",
        ),
    ],
    indirect=True,
)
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
async def test_publish_block(
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    execution_payload_blinded: bool,
    fork: Fork,
    enable_keymanager_api: bool,
    keymanager: Keymanager,
    vero: Vero,
    caplog: pytest.LogCaptureFixture,
) -> None:
    if keymanager.enabled:
        keymanager.set_graffiti(random_active_validator.pubkey, "overridden")

    # Populate the service with a proposal duty
    await beacon_chain.wait_for_next_slot()
    duty_slot = beacon_chain.current_slot

    block_proposal_service.proposer_duties[
        duty_slot // beacon_chain.SLOTS_PER_EPOCH
    ] = {
        duty_slot: {
            SchemaBeaconAPI.ProposerDuty(
                pubkey=random_active_validator.pubkey,
                validator_index=str(random_active_validator.index),
                slot=str(duty_slot),
            )
        }
    }
    block_proposal_service._last_slot_duty_started_for = 0
    block_proposal_service._last_slot_duty_completed_for = 0

    blocks_published_before = vero.metrics.vc_published_blocks_c._value.get()

    await block_proposal_service.propose_block(slot=duty_slot)

    assert any("Published block" in m for m in caplog.messages)
    assert (
        vero.metrics.vc_published_blocks_c._value.get() == blocks_published_before + 1
    )
    assert block_proposal_service._last_slot_duty_started_for == duty_slot
    assert block_proposal_service._last_slot_duty_completed_for == duty_slot

    if keymanager.enabled:
        assert any(
            "Using Keymanager-provided graffiti: overridden" in m
            for m in caplog.messages
        )


@pytest.mark.parametrize(
    argnames="cli_args",
    argvalues=[
        pytest.param({"force_json_wire_format": False}, id="Prefer SSZ"),
        pytest.param({"force_json_wire_format": True}, id="Force JSON"),
    ],
    indirect=True,
)
@pytest.mark.parametrize("block_publication_outcome", ["success", "timeout", "failure"])
async def test_publish_payload_envelope(
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    fork: Fork,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    block_publication_outcome: str,
) -> None:
    slot = beacon_chain.current_slot + 1
    duty = SchemaBeaconAPI.ProposerDuty(
        pubkey=random_active_validator.pubkey,
        validator_index=str(random_active_validator.index),
        slot=str(slot),
    )

    beacon_node = block_proposal_service.multi_beacon_node.beacon_nodes[0]
    fetch_envelope = AsyncMock(wraps=beacon_node.get_execution_payload_envelope)
    monkeypatch.setattr(beacon_node, "get_execution_payload_envelope", fetch_envelope)
    block_publication_started = asyncio.Event()
    finish_block_publication = asyncio.Event()

    async def publish_block() -> None:
        block_publication_started.set()
        await finish_block_publication.wait()
        if block_publication_outcome == "failure":
            raise RuntimeError("Block publication failed")

    block_task = asyncio.create_task(publish_block())
    envelope_task = asyncio.create_task(
        block_proposal_service._publish_payload_envelope(
            slot=slot,
            duty=duty,
            beacon_block_root=ZERO_ROOT,
            beacon_node=beacon_node,
            block_publication_task=block_task,
        )
    )
    try:
        await block_publication_started.wait()
        await asyncio.sleep(0)
        fetch_envelope.assert_not_awaited()
        if block_publication_outcome != "timeout":
            finish_block_publication.set()

        if block_publication_outcome == "failure":
            with pytest.raises(HandledRuntimeError):
                await envelope_task
            fetch_envelope.assert_not_awaited()
        else:
            await envelope_task
            fetch_envelope.assert_awaited_once()
            assert any("Published payload envelope" in m for m in caplog.messages)
            if block_publication_outcome == "timeout":
                assert not block_task.done()
                assert any(
                    "Block publication still pending" in m for m in caplog.messages
                )
    finally:
        finish_block_publication.set()
        await asyncio.gather(block_task, envelope_task, return_exceptions=True)


@pytest.mark.parametrize(
    "proposal_beacon_node_mocks",
    [
        pytest.param(0, id="No proposal beacon nodes specified"),
        pytest.param(
            2,
            id="Beacon nodes explicitly specified for block proposals",
        ),
    ],
    indirect=True,
)
async def test_block_proposal_beacon_node_urls_proposal(
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    random_active_validator: ValidatorIndexPubkey,
    beacon_node_urls_proposal: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The provided proposal beacon node URLs should be exclusively used for block proposals,
    if specified.
    """
    # Populate the service with a proposal duty
    await beacon_chain.wait_for_next_slot()
    duty_slot = beacon_chain.current_slot

    block_proposal_service.proposer_duties[
        duty_slot // beacon_chain.SLOTS_PER_EPOCH
    ] = {
        duty_slot: {
            SchemaBeaconAPI.ProposerDuty(
                pubkey=random_active_validator.pubkey,
                validator_index=str(random_active_validator.index),
                slot=str(duty_slot),
            )
        }
    }

    await block_proposal_service.propose_block(slot=duty_slot)

    _override_log_string = "Overriding beacon nodes for block proposal"
    if len(beacon_node_urls_proposal) > 0:
        assert any(_override_log_string in m for m in caplog.messages)
    else:
        assert all(_override_log_string not in m for m in caplog.messages)


async def test_conflicting_proposers_for_slot(
    block_proposal_service: BlockProposalService,
) -> None:
    duties = {
        SchemaBeaconAPI.ProposerDuty(pubkey=key, validator_index=str(i), slot="1")
        for i, key in enumerate(("alice", "bob"))
    }
    block_proposal_service.proposer_duties[0] = {1: duties}
    with pytest.raises(RuntimeError, match="Unexpected number of proposer duties"):
        block_proposal_service.duty_for_slot(1)


@pytest.mark.parametrize(
    (
        "cli_args",
        "return_self_built_payload",
        "beacon_node_mocks",
        "proposal_beacon_node_mocks",
    ),
    [
        pytest.param({}, True, 2, 0, id="stateful"),
        pytest.param(
            {"stateless_block_proposal": True}, True, 2, 0, id="stateless-ssz"
        ),
        pytest.param(
            {"stateless_block_proposal": True, "force_json_wire_format": True},
            True,
            2,
            2,
            id="stateless-json",
        ),
        pytest.param({"stateless_block_proposal": True}, False, 2, 0, id="builder"),
    ],
    indirect=True,
)
async def test_gloas_payload_routing(
    block_proposal_service: BlockProposalService,
    beacon_chain: BeaconChain,
    beacon_node_mocks: list[aiointercept],
    proposal_beacon_node_mocks: list[aiointercept],
    random_active_validator: ValidatorIndexPubkey,
    return_self_built_payload: bool,
    vero: Vero,
) -> None:
    slot = beacon_chain.current_slot + 1
    duty = SchemaBeaconAPI.ProposerDuty(
        pubkey=random_active_validator.pubkey,
        validator_index=str(random_active_validator.index),
        slot=str(slot),
    )
    await block_proposal_service._propose_block(slot, duty)
    nodes = proposal_beacon_node_mocks or beacon_node_mocks
    stateless = vero.cli_args.stateless_block_proposal
    fetches = []
    publications = []
    for node in [*beacon_node_mocks, *proposal_beacon_node_mocks]:
        for (method, url), request in node.ordered_requests:
            if url.path == f"/eth/v4/validator/blocks/{slot}":
                assert url.query["include_payload"] == str(stateless).lower()
            if method == "GET" and "execution_payload_envelopes" in url.path:
                fetches.append(node)
            if url.path == "/eth/v1/beacon/execution_payload_envelopes":
                publications.append(node)
                if stateless and vero.cli_args.force_json_wire_format:
                    assert request.captured_body is not None
                    contents = msgspec.json.decode(request.captured_body)
                    assert contents["kzg_proofs"] == ["0x" + "ab" * 48]
                    assert contents["blobs"] == ["0x" + "cd" * 131072]
    if not return_self_built_payload:
        assert not fetches
        assert not publications
    elif stateless:
        assert not fetches
        assert publications == nodes
    else:
        assert len(fetches) == 1
        assert publications == fetches
