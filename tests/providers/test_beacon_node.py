import re
from copy import copy
from unittest.mock import patch

import msgspec
import pytest
from aiohttp.hdrs import CONTENT_TYPE
from aiointercept import CallbackResult, aiointercept

from args import Timeouts
from providers import BeaconNode, Vero
from providers._headers import (
    ETH_CONSENSUS_BLOCK_VALUE,
    ETH_CONSENSUS_VERSION,
    ETH_EXECUTION_PAYLOAD_BLINDED,
    ETH_EXECUTION_PAYLOAD_VALUE,
    ContentType,
)
from providers.beacon_node import BadRequest
from schemas import SchemaShared
from spec.base import Version
from spec.common import Uint64
from tests.ssz_objects import make_block_fulu


@pytest.mark.parametrize(
    "response_content_type",
    [ContentType.JSON, ContentType.OCTET_STREAM],
)
@pytest.mark.parametrize(
    "response_fork",
    [
        pytest.param(SchemaShared.Fork.FULU, id="matching-fork"),
        pytest.param(SchemaShared.Fork.GLOAS, id="wrong-fork"),
    ],
)
async def test_produce_block_v3_response(
    response_content_type: ContentType,
    response_fork: SchemaShared.Fork,
    vero: Vero,
    beacon_node_mocks: list[aiointercept],
) -> None:
    block = make_block_fulu(slot=1, blinded=False)
    # Conflicting JSON metadata exercises the precedence of the HTTP headers.
    response_body = (
        msgspec.json.encode(
            {
                "version": response_fork,
                "execution_payload_blinded": True,
                "execution_payload_value": "1",
                "consensus_block_value": "2",
                "data": msgspec.Raw(block.to_json()),
            }
        )
        if response_content_type == ContentType.JSON
        else block.to_ssz()
    )

    response_headers = {
        CONTENT_TYPE: response_content_type.value,
        ETH_CONSENSUS_VERSION: response_fork.value,
        ETH_EXECUTION_PAYLOAD_BLINDED: "false",
        ETH_EXECUTION_PAYLOAD_VALUE: "3",
        ETH_CONSENSUS_BLOCK_VALUE: "4",
    }

    mocked_responses = beacon_node_mocks[0]
    mocked_responses.get(
        re.compile(
            rf"{re.escape(mocked_responses.server_url)}/eth/v3/validator/blocks/1\?"
        ),
        body=response_body,
        headers=response_headers,
    )
    beacon_node = BeaconNode(
        base_url=mocked_responses.server_url,
        vero=vero,
    )
    beacon_node._force_json_wire_format = response_content_type == ContentType.JSON
    try:
        request = beacon_node.produce_block(
            slot=1,
            graffiti=b"",
            builder_boost_factor="90",
            randao_reveal="0x" + "00" * 96,
            fork=SchemaShared.Fork.FULU,
            encoded_builder_config=None,
        )
        if response_fork != SchemaShared.Fork.FULU:
            with pytest.raises(ValueError, match="Expected fork fulu, got gloas"):
                await request
            return
        response = await request
    finally:
        await beacon_node.client_session.close()

    assert response.block == block
    assert response.execution_payload_value == 3
    assert response.consensus_block_value == 4
    assert response.builder_url is None


@pytest.mark.parametrize(
    "spec_mismatch",
    [
        pytest.param(False, id="match"),
        pytest.param(True, id="mismatch"),
    ],
)
@pytest.mark.parametrize(
    argnames="cli_args",
    argvalues=[
        pytest.param(
            {
                "ignore_spec_mismatch": False,
            },
            id="spec mismatch not ignored",
        ),
        pytest.param(
            {
                "ignore_spec_mismatch": True,
            },
            id="spec mismatch ignored",
        ),
    ],
    indirect=["cli_args"],
)
async def test_initialize_spec_mismatch(
    spec_mismatch: bool,
    vero: Vero,
    beacon_node_mocks: list[aiointercept],
) -> None:
    """The BeaconNode should fail to initialize on a spec mismatch."""
    m = beacon_node_mocks[0]
    spec_to_return = vero.spec
    if spec_mismatch:
        spec_to_return = copy(vero.spec)
        spec_to_return.SLOTS_PER_EPOCH = Uint64(5)
        spec_to_return.ELECTRA_FORK_VERSION = Version("0x00abcdef")

    m.get(
        url=f"{m.server_url}/eth/v1/config/spec",
        callback=lambda *args, **kwargs: CallbackResult(
            payload=dict(data=spec_to_return.to_obj()),
        ),
    )

    bn = BeaconNode(
        base_url=m.server_url,
        vero=vero,
    )
    if not spec_mismatch or vero.cli_args.ignore_spec_mismatch:
        # No mismatch, or mismatch explicitly ignored -> init should not raise
        await bn._initialize_full()
        assert bn.initialized is True
    else:
        with pytest.raises(
            ValueError,
            match=re.escape(
                f"Spec values returned by beacon node {bn.netloc} not equal to hardcoded spec values. Use the `--ignore-spec-mismatch` flag to ignore this error."
            ),
        ):
            await bn._initialize_full()

    await bn.client_session.close()


async def test_subscribe_to_events_bad_request(
    vero: Vero,
    beacon_node_mocks: list[aiointercept],
) -> None:
    server = beacon_node_mocks[0]
    server.get(
        re.compile(rf"{re.escape(server.server_url)}/eth/v1/events\?"),
        status=400,
        body=b'{"code":400,"message":"unable to parse query"}',
    )
    beacon_node = BeaconNode(base_url=server.server_url, vero=vero)
    try:
        with pytest.raises(BadRequest, match="unable to parse query"):  # noqa: PT012
            async for _ in beacon_node.subscribe_to_events(topics=["head_v2"]):
                pytest.fail("Unexpected event from a failed subscription")
    finally:
        await beacon_node.client_session.close()


async def test_beacon_node_timeouts(vero: Vero) -> None:
    vero.cli_args.timeouts = Timeouts(
        beacon_node_connect_ms=750,
        beacon_node_request_ms=12500,
        beacon_node_event_stream_ms=45000,
        beacon_node_attestation_data_ms=800,
        beacon_node_block_root_ms=1500,
    )
    node = BeaconNode(base_url="http://localhost:5052", vero=vero)
    try:
        assert node.client_session.timeout.sock_connect == 0.75
        assert node.client_session.timeout.total == 12.5

        with patch.object(node, "_make_request", side_effect=TimeoutError) as request:
            with pytest.raises(TimeoutError):
                await node.produce_attestation_data(slot=1)
            assert request.call_args.kwargs["timeout"].total == 0.8

            with pytest.raises(TimeoutError):
                await node.get_block_root(block_id="head")
            assert request.call_args.kwargs["timeout"].total == 1.5

        with patch.object(node.client_session, "get", side_effect=TimeoutError) as get:
            with pytest.raises(TimeoutError):
                await anext(aiter(node.subscribe_to_events(topics=["head_v2"])))
            assert get.call_args.kwargs["timeout"].sock_read == 45
    finally:
        await node.client_session.close()


@pytest.mark.parametrize("status", [200, 202, 201])
@pytest.mark.parametrize(
    "endpoint",
    [
        "/eth/v2/beacon/blocks",
        "/eth/v2/beacon/blinded_blocks",
        "/eth/v1/beacon/execution_payload_envelopes",
    ],
)
async def test_publish_status(
    status: int,
    endpoint: str,
    vero: Vero,
    beacon_node_mocks: list[aiointercept],
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = beacon_node_mocks[0]
    server.post(f"{server.server_url}{endpoint}", status=status, body=b"")
    node = BeaconNode(base_url=server.server_url, vero=vero)
    try:
        if endpoint.endswith("/blocks"):
            await node.publish_block_v2(
                SchemaShared.Fork.FULU, b"{}", None, ContentType.JSON
            )
        elif endpoint.endswith("/blinded_blocks"):
            await node.publish_blinded_block_v2(
                SchemaShared.Fork.FULU, b"{}", ContentType.JSON
            )
        else:
            await node.publish_execution_payload_envelope(
                b"{}", SchemaShared.Fork.GLOAS, ContentType.JSON
            )
    finally:
        await node.client_session.close()

    warnings = [
        r.message
        for r in caplog.records
        if r.levelname == "WARNING" and endpoint in r.message
    ]
    if status == 200:
        assert not warnings
    else:
        assert len(warnings) == 1
        assert node.netloc in warnings[0]
        assert f"HTTP {status}" in warnings[0]
        assert ("validation failed" in warnings[0]) == (status == 202)
