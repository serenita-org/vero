import asyncio
import re
from dataclasses import dataclass
from functools import partial

import pytest
from aiohttp.hdrs import CONTENT_TYPE
from aiohttp.web_exceptions import HTTPRequestTimeout
from aiointercept import CallbackResult, aiointercept

from providers import MultiBeaconNode
from providers._headers import (
    ETH_BUILDER_URL,
    ETH_CONSENSUS_BLOCK_VALUE,
    ETH_CONSENSUS_VERSION,
    ETH_EXECUTION_PAYLOAD_INCLUDED,
    ETH_EXECUTION_PAYLOAD_VALUE,
    ContentType,
)
from schemas import SchemaBeaconAPI, SchemaShared
from tests.ssz_objects import make_block_gloas


@dataclass(frozen=True)
class BlockResponse:
    execution_value: str = "100"
    consensus_value: str = "50"
    delay: float = 0
    slot: int = 1
    body: bytes | None = None
    content_type: ContentType = ContentType.OCTET_STREAM


@pytest.mark.parametrize("beacon_node_mocks", [3], indirect=True)
@pytest.mark.parametrize(
    ("responses", "remaining_soft_timeout_s", "expected_node", "expected_value"),
    [
        pytest.param(
            {
                "a": BlockResponse(),
                "b": BlockResponse("140", "60"),
                "c": BlockResponse("160", "30"),
            },
            0.2,
            "b",
            200,
            id="highest-combined-value",
        ),
        pytest.param(
            {"a": BlockResponse(), "b": BlockResponse("150"), "c": None},
            0.2,
            "b",
            200,
            id="one-failed-request",
        ),
        pytest.param(
            {"a": BlockResponse(), "b": None, "c": None},
            0.2,
            "a",
            150,
            id="two-failed-requests",
        ),
        pytest.param(
            {"a": None, "b": None, "c": None},
            0.2,
            None,
            None,
            id="all-requests-failed",
        ),
        pytest.param(
            {
                "a": BlockResponse(),
                "b": BlockResponse("200", delay=0.01),
                "c": BlockResponse("1000", delay=0.5),
            },
            0.2,
            "b",
            250,
            id="higher-value-after-timeout",
        ),
        pytest.param(
            # Prysm can return empty value headers (prysm#15174).
            {"a": BlockResponse("", ""), "b": None, "c": None},
            0.2,
            "a",
            0,
            id="empty-value-headers",
        ),
        pytest.param(
            {
                "a": BlockResponse("1000", body=b""),
                "b": BlockResponse("1500", slot=0),
                "c": BlockResponse(delay=0.01),
            },
            0.2,
            "c",
            150,
            id="ignore-unusable-responses",
        ),
        pytest.param(
            {
                "a": BlockResponse("1000", body=b""),
                "b": BlockResponse("1500", slot=0),
                "c": BlockResponse(delay=0.01),
            },
            0.0,
            "c",
            150,
            id="ignore-unusable-responses-after-timeout",
        ),
        pytest.param(
            {"a": BlockResponse(), "b": BlockResponse("1500", delay=0.1), "c": None},
            0.0,
            "a",
            150,
            id="first-usable-after-timeout",
        ),
        pytest.param(
            {
                "a": BlockResponse("1000", body=b""),
                "b": BlockResponse(delay=0.4),
                "c": BlockResponse("1500", delay=0.8),
            },
            0.2,
            "b",
            150,
            id="first-usable-after-positive-timeout",
        ),
        pytest.param(
            {
                "a": BlockResponse(body=b""),
                "b": BlockResponse(slot=0),
                "c": BlockResponse(slot=2),
            },
            0.2,
            None,
            None,
            id="all-blocks-invalid",
        ),
        pytest.param(
            {
                "a": BlockResponse("1000", body=b"{", content_type=ContentType.JSON),
                "b": BlockResponse(),
                "c": None,
            },
            0.2,
            "b",
            150,
            id="ignore-malformed-json-response",
        ),
    ],
)
async def test_produce_block(
    responses: dict[str, BlockResponse | None],
    remaining_soft_timeout_s: float,
    expected_node: str | None,
    expected_value: int | None,
    multi_beacon_node: MultiBeaconNode,
    beacon_nodes_by_name: dict[str, aiointercept],
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def respond(
        response: BlockResponse | None, node: str, *_args: object, **_kwargs: object
    ) -> CallbackResult:
        if response is None:
            raise HTTPRequestTimeout
        if response.delay:
            await asyncio.sleep(response.delay)
        return CallbackResult(
            body=response.body
            if response.body is not None
            else make_block_gloas(slot=response.slot, builder_index=123).to_ssz(),
            headers={
                CONTENT_TYPE: response.content_type.value,
                ETH_CONSENSUS_VERSION: SchemaShared.Fork.GLOAS.value,
                ETH_EXECUTION_PAYLOAD_VALUE: response.execution_value,
                ETH_CONSENSUS_BLOCK_VALUE: response.consensus_value,
                ETH_EXECUTION_PAYLOAD_INCLUDED: "false",
                ETH_BUILDER_URL: f"https://builder-{node}.example",
            },
        )

    for node, response in responses.items():
        server_mock = beacon_nodes_by_name[node]
        server_mock.post(
            url=re.compile(
                rf"{re.escape(server_mock.server_url)}/eth/v4/validator/blocks/1\?"
            ),
            callback=partial(respond, response, node),
        )

    request = multi_beacon_node.produce_block(
        slot=1,
        graffiti=b"",
        builder_config=SchemaBeaconAPI.BuilderConfig(
            min_bid="0", builder_boost_factor="90", builders=[]
        ),
        randao_reveal="randao",
        fork=SchemaShared.Fork.GLOAS,
        remaining_soft_timeout_s=remaining_soft_timeout_s,
    )
    if expected_node is None:
        with pytest.raises(
            RuntimeError, match="Failed to get a usable block from all beacon nodes"
        ):
            await request
        return

    block, beacon_node, builder_url = await request
    assert block == make_block_gloas(slot=1, builder_index=123)
    assert str(beacon_node.base_url) == beacon_nodes_by_name[expected_node].server_url
    assert builder_url == f"https://builder-{expected_node}.example"
    assert expected_value is not None
    assert f"Proceeding with best block by value: {expected_value:,}" in caplog.messages

    expected_response = responses[expected_node]
    assert expected_response is not None
    if 0 < remaining_soft_timeout_s < expected_response.delay:
        messages = caplog.messages
        timeout_index = messages.index("Block production timeout reached.")
        assert any(
            message.startswith("Failed to get a usable block from ")
            for message in messages[:timeout_index]
        )
        # The winner arrived after the timer and was selected before any other response.
        assert [
            message.split(" returned block with", 1)[0]
            for message in messages[timeout_index + 1 :]
            if " returned block with" in message
        ] == [beacon_node.netloc]
