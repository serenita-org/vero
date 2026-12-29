import asyncio
import os
import random
import re
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

import msgspec
import pytest
from aiohttp.hdrs import ACCEPT, CONTENT_TYPE
from aiointercept import CallbackResult, aiointercept
from ssz_z import NativeValue, get_type
from yarl import URL

from providers import BeaconChain
from providers._headers import (
    ETH_BLOB_DATA_INCLUDED,
    ETH_CONSENSUS_BLOCK_VALUE,
    ETH_CONSENSUS_VERSION,
    ETH_EXECUTION_PAYLOAD_BLINDED,
    ETH_EXECUTION_PAYLOAD_INCLUDED,
    ETH_EXECUTION_PAYLOAD_VALUE,
    ContentType,
)
from schemas import SchemaBeaconAPI
from schemas.shared import Fork
from schemas.validator import ValidatorIndexPubkey
from services.block_proposal import BUILDER_INDEX_SELF_BUILD
from spec import BeaconBlock, preset_types
from spec.base import SpecGloas
from spec.constants import (
    SYNC_COMMITTEE_SUBNET_COUNT,
    TARGET_AGGREGATORS_PER_COMMITTEE,
)
from tests.beacon_api_spec import BeaconAPISpec
from tests.ssz_objects import (
    BYTES_PER_BLS_SIGNATURE,
    ZERO_ROOT,
    bitlist,
    bitvector,
    make_attestation,
    make_attestation_data,
    make_block_fulu,
    make_block_gloas,
    make_contribution,
    make_execution_payload_envelope_gloas,
)


def _json_response(
    body: bytes = b"", *, headers: Mapping[str, str] | None = None
) -> CallbackResult:
    return CallbackResult(
        body=body,
        headers={**(headers or {}), CONTENT_TYPE: ContentType.JSON.value},
    )


def _data_response(data: bytes, **metadata: Any) -> bytes:
    return msgspec.json.encode({**metadata, "data": msgspec.Raw(data)})


@pytest.fixture
def execution_payload_blinded(request: pytest.FixtureRequest) -> bool:
    return getattr(request, "param", False)


@pytest.fixture
def return_self_built_payload(request: pytest.FixtureRequest) -> bool:
    return getattr(request, "param", False)


@pytest.fixture
def sync_duties_response(
    validators: list[ValidatorIndexPubkey],
) -> dict[int, SchemaBeaconAPI.GetSyncDutiesResponse]:
    def default_response() -> SchemaBeaconAPI.GetSyncDutiesResponse:
        return SchemaBeaconAPI.GetSyncDutiesResponse(
            execution_optimistic=False,
            data=[
                SchemaBeaconAPI.SyncDuty(
                    pubkey=v.pubkey,
                    validator_index=str(v.index),
                    validator_sync_committee_indices=["0"],
                )
                for v in validators
            ],
        )

    return defaultdict(default_response)


@pytest.fixture
def _mocked_beacon_node_endpoints(
    validators: list[ValidatorIndexPubkey],
    spec: SpecGloas,
    beacon_chain: BeaconChain,
    beacon_node_mocks: list[aiointercept],
    proposal_beacon_node_mocks: list[aiointercept],
    execution_payload_blinded: bool,
    return_self_built_payload: bool,
    sync_duties_response: dict[int, SchemaBeaconAPI.GetSyncDutiesResponse],
    beacon_api_spec: BeaconAPISpec | None,
) -> None:
    def _validate_response(
        method: str, url: URL, response: CallbackResult
    ) -> CallbackResult:
        body = response.body
        assert isinstance(body, (str, bytes))
        assert response.payload is None
        headers = response.headers
        assert headers is not None, f"Missing response headers for {method} {url}"
        assert isinstance(headers.get(CONTENT_TYPE), str), (
            f"Missing or invalid {CONTENT_TYPE} response header for {method} {url}"
        )
        if beacon_api_spec is not None:
            beacon_api_spec.validate_response(
                method, url, status=response.status, headers=headers, body=body
            )
        return response

    async def _mocked_event_stream(url: URL, **kwargs: Any) -> CallbackResult:
        if beacon_api_spec is not None:
            beacon_api_spec.validate_request("GET", url, kwargs)

        # Mock open event stream without sending any data over it
        await asyncio.Event().wait()
        raise AssertionError("Unreachable")

    def _mocked_beacon_api_endpoints_get(url: URL, **kwargs: Any) -> CallbackResult:
        if re.match("/eth/v1/config/spec", url.raw_path):
            return _json_response(msgspec.json.encode({"data": spec.to_obj()}))

        if re.match("/eth/v1/node/version", url.raw_path):
            return _json_response(
                msgspec.json.encode({"data": {"version": "beacon-node/test"}})
            )

        if re.match(r"/eth/v2/validator/duties/proposer/\d+", url.raw_path):
            # This endpoint returns all proposer duties for the epoch
            epoch_no = int(url.raw_path.split("/")[-1])

            proposer_duties = []
            for duty_slot in range(
                epoch_no * spec.SLOTS_PER_EPOCH, (epoch_no + 1) * spec.SLOTS_PER_EPOCH
            ):
                # For our managed validators, only schedule duties for the next 2 slots
                # so we don't block the shutdown_handler for long
                if duty_slot <= beacon_chain.current_slot + 2:
                    proposer = random.choice(validators)
                    proposer_duties.append(
                        SchemaBeaconAPI.ProposerDuty(
                            pubkey=proposer.pubkey,
                            validator_index=str(proposer.index),
                            slot=str(duty_slot),
                        ),
                    )
                else:
                    proposer_duties.append(
                        SchemaBeaconAPI.ProposerDuty(
                            pubkey="0x" + os.urandom(48).hex(),
                            validator_index=str(random.randint(0, 1_000_000)),
                            slot=str(duty_slot),
                        ),
                    )

            return _json_response(
                msgspec.json.encode(
                    SchemaBeaconAPI.GetProposerDutiesResponse(
                        dependent_root="0xab09edd9380f8451c3ff5c809821174a36dce606fea8b5ea35ea936915dbf889",
                        execution_optimistic=False,
                        data=proposer_duties,
                    )
                )
            )

        if re.match("/eth/v3/validator/blocks/.*", url.raw_path):
            slot = int(url.raw_path.split("/")[-1])
            headers = kwargs["headers"]

            fork = beacon_chain.current_fork
            _data = make_block_fulu(slot=slot, blinded=execution_payload_blinded)

            # Not correct parsing but sufficient for our purposes
            response_content_type = (
                ContentType.OCTET_STREAM
                if ContentType.OCTET_STREAM.value in headers[ACCEPT]
                else ContentType.JSON
            )

            exec_payload_value = random.randint(0, 10_000_000)
            consensus_block_value = random.randint(0, 10_000_000)
            headers = {
                CONTENT_TYPE: response_content_type.value,
                ETH_CONSENSUS_VERSION: fork.value,
                ETH_EXECUTION_PAYLOAD_BLINDED: str(execution_payload_blinded).lower(),
                ETH_EXECUTION_PAYLOAD_VALUE: str(exec_payload_value),
                ETH_CONSENSUS_BLOCK_VALUE: str(consensus_block_value),
            }

            if response_content_type == ContentType.OCTET_STREAM:
                return CallbackResult(body=_data.to_ssz(), headers=headers)

            return CallbackResult(
                body=_data_response(
                    _data.to_json(),
                    version=fork,
                    execution_payload_blinded=execution_payload_blinded,
                    execution_payload_value=str(exec_payload_value),
                    consensus_block_value=str(consensus_block_value),
                ),
                headers=headers,
            )

        if re.match("/eth/v1/validator/attestation_data", url.raw_path):
            att_data = make_attestation_data(
                slot=int(url.query["slot"]),
                index=int(url.query["committee_index"]),
                beacon_block_root="0x9f19cc6499596bdf19be76d80b878ee3326e68cf2ed69cbada9a1f4fe13c51b3",
                source={
                    "epoch": str(beacon_chain.current_epoch),
                    "root": ZERO_ROOT,
                },
            )
            return _json_response(_data_response(att_data.to_json()))

        if re.match("/eth/v1/validator/payload_attestation_data", url.raw_path):
            payload_attestation_data = preset_types(
                Fork.GLOAS
            ).payload_attestation_data.from_json(
                msgspec.json.encode(
                    {
                        "beacon_block_root": "0x" + os.urandom(32).hex(),
                        "slot": url.query["slot"],
                        "payload_present": True,
                        "blob_data_available": True,
                    }
                )
            )
            return _json_response(
                _data_response(
                    payload_attestation_data.to_json(), version=Fork.GLOAS.value
                ),
                headers={ETH_CONSENSUS_VERSION: beacon_chain.current_fork.value},
            )

        if re.match("/eth/v2/validator/aggregate_attestation", url.raw_path):
            if beacon_chain.current_fork not in (
                Fork.FULU,
                Fork.GLOAS,
            ):
                raise NotImplementedError(
                    f"Unsupported fork {beacon_chain.current_fork}"
                )

            fork = beacon_chain.current_fork

            committee_bits = [False] * spec.MAX_COMMITTEES_PER_SLOT
            committee_bits[int(url.query["committee_index"])] = True
            _committee_bits = bitvector(spec.MAX_COMMITTEES_PER_SLOT, committee_bits)
            _agg_bitlist_size = (
                spec.MAX_VALIDATORS_PER_COMMITTEE * spec.MAX_COMMITTEES_PER_SLOT
            )
            # Populating the full bitlist is expensive
            # -> a smaller agg bits bitlist is fine for testing purposes too
            _agg_bits = [1, 0, 1, 0, 1, 1, 1, 0, 1, 1]
            aggregate_attestation = make_attestation(
                aggregation_bits=bitlist(_agg_bitlist_size, _agg_bits),
                data=msgspec.Raw(
                    make_attestation_data(
                        slot=int(url.query["slot"]),
                        index=0,
                        beacon_block_root="0x9f19cc6499596bdf19be76d80b878ee3326e68cf2ed69cbada9a1f4fe13c51b3",
                        source={
                            "epoch": "5",
                            "root": "0xfd87176458a22999a87872fc9cbbba38bdeeb37847091875fb4ff82dd3d05abf",
                        },
                        target={
                            "epoch": "6",
                            "root": "0x62e8fb27f17e5fb962503a56f07d14b5bf8710fb6b53bc9ef78f04c82d46a460",
                        },
                    ).to_json()
                ),
                signature="0x4992b42d8d9b7827accbc94523fb1f98f866bd53105155907179238e00dfec8ab4618de8ff0361c818e5703a191ad16beedeff4c4341ac3fe3c935e01ffbc2199b7212d371f0dcf5bd2db993c51d9554609235a4a86d1f0e85074d014f8e494b",
                committee_bits=_committee_bits,
            )

            return _json_response(
                _data_response(aggregate_attestation.to_json(), version=fork.value),
                headers={ETH_CONSENSUS_VERSION: fork.value},
            )

        if re.match("/eth/v1/beacon/blocks/head/root", url.raw_path):
            return _json_response(
                msgspec.json.encode(
                    SchemaBeaconAPI.GetBlockRootResponse(
                        execution_optimistic=False,
                        finalized=False,
                        data=SchemaBeaconAPI.BlockRoot(
                            root="0x" + os.urandom(32).hex()
                        ),
                    )
                )
            )

        if re.match("/eth/v1/validator/sync_committee_contribution", url.raw_path):
            sync_subcommittee_size = (
                spec.SYNC_COMMITTEE_SIZE // SYNC_COMMITTEE_SUBNET_COUNT
            )
            contribution = make_contribution(
                slot=int(url.query["slot"]),
                beacon_block_root=url.query["beacon_block_root"],
                subcommittee_index=int(url.query["subcommittee_index"]),
                aggregation_bits=bitvector(
                    sync_subcommittee_size,
                    (random.choice([0, 1]) for _ in range(sync_subcommittee_size)),
                ),
                signature="0x" + os.urandom(BYTES_PER_BLS_SIGNATURE).hex(),
            )

            return _json_response(_data_response(contribution.to_json()))

        if re.match("/eth/v1/validator/execution_payload_envelopes/.*", url.raw_path):
            beacon_block_root = url.raw_path.split("/")[-1]
            envelope = make_execution_payload_envelope_gloas(
                beacon_block_root=beacon_block_root
            )
            request_headers = kwargs["headers"]
            response_content_type = (
                ContentType.OCTET_STREAM
                if ContentType.OCTET_STREAM.value in request_headers[ACCEPT]
                else ContentType.JSON
            )
            headers = {
                CONTENT_TYPE: response_content_type.value,
                ETH_CONSENSUS_VERSION: Fork.GLOAS.value,
            }
            body = (
                envelope.to_ssz()
                if response_content_type is ContentType.OCTET_STREAM
                else _data_response(envelope.to_json(), version=Fork.GLOAS.value)
            )
            return CallbackResult(body=body, headers=headers)

        raise NotImplementedError(
            f"Beacon API response for GET {url} does not have a mock handler",
        )

    def _mocked_beacon_api_endpoints_post(url: URL, **kwargs: Any) -> CallbackResult:
        if re.match(r"/eth/v1/beacon/states/\w*/validators", url.raw_path):
            data = msgspec.json.decode(kwargs["data"])
            ids = data["ids"]
            statuses = data.get("statuses")

            return_list = []
            for validator in validators:
                if validator.pubkey not in ids:
                    continue

                if statuses is not None and validator.status.value not in statuses:
                    continue

                return_list.append(
                    SchemaBeaconAPI.ValidatorInfo(
                        index=str(validator.index),
                        balance="32000000000",
                        status=validator.status,
                        validator=SchemaBeaconAPI.Validator(
                            pubkey=validator.pubkey,
                            withdrawal_credentials=ZERO_ROOT,
                            effective_balance="32000000000",
                            slashed=False,
                            activation_eligibility_epoch="0",
                            activation_epoch="0",
                            exit_epoch="123",
                            withdrawable_epoch="234",
                        ),
                    )
                )

            return _json_response(
                msgspec.json.encode(
                    SchemaBeaconAPI.GetStateValidatorsResponse(
                        execution_optimistic=False,
                        finalized=False,
                        data=return_list,
                    )
                )
            )

        if re.match("/eth/v1/validator/prepare_beacon_proposer", url.raw_path):
            return _json_response()

        if re.match("/eth/v1/validator/proposer_preferences", url.raw_path):
            return _json_response()

        if url.path == "/eth/v1/validator/builder_preferences":
            return _json_response()

        if re.match("/eth/v1/validator/register_validator", url.raw_path):
            return _json_response()

        if re.match("/eth/v4/validator/blocks/.*", url.raw_path):
            slot = int(url.raw_path.split("/")[-1])
            params = url.query
            included = params["include_payload"] == "true" and return_self_built_payload

            request_headers = kwargs["headers"]
            fork = Fork(request_headers[ETH_CONSENSUS_VERSION])
            builder_index = (
                BUILDER_INDEX_SELF_BUILD if return_self_built_payload else 123
            )
            block = make_block_gloas(slot=slot, builder_index=builder_index)
            if included:
                envelope = make_execution_payload_envelope_gloas(
                    beacon_block_root=block.block_hash_tree_root()
                ).to_obj()
                envelope["builder_index"] = str(builder_index)
                envelope["parent_beacon_block_root"] = block.header_dict()[
                    "parent_root"
                ]
                envelope["payload"]["slot_number"] = str(slot)
                contents = get_type(
                    "BeaconBlockContents", fork=fork.value, preset=preset_types().preset
                ).load_json(
                    msgspec.json.encode(
                        dict(
                            block=block.to_obj(),
                            execution_payload_envelope=envelope,
                            kzg_proofs=["0x" + "ab" * 48],
                            blobs=["0x" + "cd" * 131072],
                        )
                    )
                )
                proposal: NativeValue | BeaconBlock = contents
            else:
                proposal = block

            # Not correct parsing but sufficient for our purposes
            response_content_type = (
                ContentType.OCTET_STREAM
                if ContentType.OCTET_STREAM.value in request_headers[ACCEPT]
                else ContentType.JSON
            )

            exec_payload_value = random.randint(0, 10_000_000)
            consensus_block_value = random.randint(0, 10_000_000)
            headers = {
                CONTENT_TYPE: response_content_type.value,
                ETH_CONSENSUS_VERSION: fork.value,
                ETH_EXECUTION_PAYLOAD_INCLUDED: str(included).lower(),
                ETH_EXECUTION_PAYLOAD_VALUE: str(exec_payload_value),
                ETH_CONSENSUS_BLOCK_VALUE: str(consensus_block_value),
            }

            if response_content_type == ContentType.OCTET_STREAM:
                return CallbackResult(body=proposal.to_ssz(), headers=headers)

            return CallbackResult(
                body=_data_response(
                    proposal.to_json(),
                    version=fork,
                    execution_payload_included=included,
                    execution_payload_value=str(exec_payload_value),
                    consensus_block_value=str(consensus_block_value),
                ),
                headers=headers,
            )

        if re.match("/eth/v2/beacon/blocks", url.raw_path):
            headers = kwargs["headers"]
            fork = Fork[headers[ETH_CONSENSUS_VERSION].upper()]

            assert fork == beacon_chain.current_fork

            if fork is Fork.FULU:
                type_name = "SignedBeaconBlockContents"
            elif fork is Fork.GLOAS:
                type_name = "SignedBeaconBlock"
            else:
                raise NotImplementedError(f"Unsupported fork {fork}")

            signed_block_type = get_type(
                type_name, fork=fork.value, preset=preset_types().preset
            )
            if headers[CONTENT_TYPE] == ContentType.JSON.value:
                _ = signed_block_type.load_json(kwargs["data"])
            else:
                _ = signed_block_type.load_ssz(kwargs["data"])

            return _json_response()

        if re.match("/eth/v1/beacon/execution_payload_envelopes", url.raw_path):
            headers = kwargs["headers"]
            signed_envelope_type = get_type(
                "SignedExecutionPayloadEnvelopeContents"
                if headers[ETH_BLOB_DATA_INCLUDED] == "true"
                else "SignedExecutionPayloadEnvelope",
                fork="gloas",
                preset=preset_types().preset,
            )
            if headers[CONTENT_TYPE] == ContentType.JSON.value:
                _ = signed_envelope_type.load_json(kwargs["data"])
            else:
                _ = signed_envelope_type.load_ssz(kwargs["data"])
            return _json_response()

        if re.match("/eth/v2/beacon/blinded_blocks", url.raw_path):
            headers = kwargs["headers"]
            fork = Fork[headers[ETH_CONSENSUS_VERSION].upper()]

            if fork is not Fork.FULU:
                raise NotImplementedError(f"Unsupported fork {fork}")

            assert fork == beacon_chain.current_fork

            signed_block_type = get_type(
                "SignedBlindedBeaconBlock",
                fork=fork.value,
                preset=preset_types().preset,
            )
            if headers[CONTENT_TYPE] == ContentType.JSON.value:
                _ = signed_block_type.load_json(kwargs["data"])
            else:
                _ = signed_block_type.load_ssz(kwargs["data"])

            return _json_response()

        if re.match(r"/eth/v1/validator/duties/attester/\d+", url.raw_path):
            epoch_no = int(url.raw_path.split("/")[-1])

            # This endpoint returns only duties for the validators
            # specified in the response
            attester_duties = []
            for v in validators:
                # We want to schedule our validator's duties to happen soon
                last_slot_in_epoch = (epoch_no + 1) * spec.SLOTS_PER_EPOCH - 1
                if beacon_chain.current_slot == last_slot_in_epoch:
                    # Last slot in epoch, don't schedule anything anymore,
                    # we'll attest in the next epoch
                    continue

                # Schedule our validators to attest in the next scheduled slot
                duty_slot = beacon_chain.current_slot + 1
                attester_duties.append(
                    SchemaBeaconAPI.AttesterDuty(
                        pubkey=v.pubkey,
                        validator_index=str(v.index),
                        committee_index=str(
                            random.randint(
                                0,
                                TARGET_AGGREGATORS_PER_COMMITTEE,
                            )
                        ),
                        committee_length=str(TARGET_AGGREGATORS_PER_COMMITTEE),
                        committees_at_slot=str(random.randint(0, 10)),
                        validator_committee_index=str(
                            random.randint(
                                0,
                                TARGET_AGGREGATORS_PER_COMMITTEE,
                            )
                        ),
                        slot=str(duty_slot),
                    ),
                )

            return _json_response(
                msgspec.json.encode(
                    SchemaBeaconAPI.GetAttesterDutiesResponse(
                        dependent_root="0xab09edd9380f8451c3ff5c809821174a36dce606fea8b5ea35ea936915dbf889",
                        execution_optimistic=False,
                        data=attester_duties,
                    )
                )
            )

        if re.match("/eth/v1/validator/beacon_committee_subscriptions", url.raw_path):
            _ = msgspec.json.decode(
                kwargs["data"].decode(),
                type=list[SchemaBeaconAPI.SubscribeToBeaconCommitteeSubnetRequestBody],
            )
            return _json_response()

        if re.match("/eth/v2/beacon/pool/attestations", url.raw_path):
            if beacon_chain.current_fork in (
                Fork.FULU,
                Fork.GLOAS,
            ):
                attestations = msgspec.json.decode(
                    kwargs["data"], type=list[msgspec.Raw]
                )
                attestation = preset_types().single_attestation.from_json(
                    bytes(attestations[0])
                )
            else:
                raise NotImplementedError(
                    f"Unsupported fork {beacon_chain.current_fork}"
                )

            assert (
                attestation.to_obj()["data"]["beacon_block_root"]
                == "0x9f19cc6499596bdf19be76d80b878ee3326e68cf2ed69cbada9a1f4fe13c51b3"
            )

            return _json_response()

        if re.match("/eth/v2/validator/aggregate_and_proofs", url.raw_path):
            return _json_response()

        if re.match(r"/eth/v1/validator/duties/sync/\d+", url.raw_path):
            epoch = int(url.name)
            return _json_response(msgspec.json.encode(sync_duties_response[epoch]))

        if re.match(r"/eth/v1/validator/duties/ptc/\d+", url.raw_path):
            current_slot = beacon_chain.current_slot
            ptc_duties = []
            for duty_slot in range(
                current_slot, current_slot + beacon_chain.SLOTS_PER_EPOCH
            ):
                # assign a PTC to a random validator in every slot of this epoch
                v = random.choice(validators)
                ptc_duties.append(
                    SchemaBeaconAPI.PtcDuty(
                        pubkey=v.pubkey,
                        validator_index=str(v.index),
                        slot=str(duty_slot),
                    )
                )

            return _json_response(
                msgspec.json.encode(
                    SchemaBeaconAPI.GetPtcDutiesResponse(
                        dependent_root="0xab09edd9380f8451c3ff5c809821174a36dce606fea8b5ea35ea936915dbf889",
                        execution_optimistic=False,
                        data=ptc_duties,
                    )
                )
            )

        if re.match("/eth/v1/beacon/pool/payload_attestations", url.raw_path):
            return _json_response()

        if re.match("/eth/v1/validator/sync_committee_subscriptions", url.raw_path):
            return _json_response()

        if re.match("/eth/v1/beacon/pool/sync_committees", url.raw_path):
            return _json_response()

        if re.match("/eth/v1/validator/contribution_and_proofs", url.raw_path):
            return _json_response()

        raise NotImplementedError(
            f"Beacon API response for POST {url} does not have a mock handler",
        )

    def _mocked_beacon_api_endpoints_get_validated(
        url: URL, **kwargs: Any
    ) -> CallbackResult:
        if beacon_api_spec is not None:
            beacon_api_spec.validate_request("GET", url, kwargs)
        return _validate_response(
            "GET", url, _mocked_beacon_api_endpoints_get(url, **kwargs)
        )

    def _mocked_beacon_api_endpoints_post_validated(
        url: URL, **kwargs: Any
    ) -> CallbackResult:
        if beacon_api_spec is not None:
            beacon_api_spec.validate_request("POST", url, kwargs)
        return _validate_response(
            "POST", url, _mocked_beacon_api_endpoints_post(url, **kwargs)
        )

    for server_mock in [*beacon_node_mocks, *proposal_beacon_node_mocks]:
        base_url = re.escape(server_mock.server_url)
        server_mock.get(
            url=re.compile(rf"{base_url}/eth/v1/events(?:\?|$)"),
            callback=_mocked_event_stream,
            repeat=True,
        )
        server_mock.get(
            url=re.compile(rf"{base_url}/eth/"),
            callback=_mocked_beacon_api_endpoints_get_validated,
            repeat=True,
        )
        server_mock.post(
            url=re.compile(rf"{base_url}/eth/"),
            callback=_mocked_beacon_api_endpoints_post_validated,
            repeat=True,
        )
