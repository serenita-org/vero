import logging
from pathlib import Path
from typing import Any

import pytest

from args import CLIArgs, get_parser, log_cli_arg_values, parse_cli_args
from spec.configs import Network
from spec.utils import encode_graffiti

MINIMUM_ARG_LIST = [
    "--network=hoodi",
    "--remote-signer-url=http://signer:9000",
    "--beacon-node-urls=http://beacon-node:5052",
    "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
]


@pytest.mark.parametrize(
    argnames=(
        "list_of_args",
        "expected_error_message",
        "expected_attr_values",
        "expected_log_messages",
    ),
    argvalues=[
        pytest.param(
            [],
            "the following arguments are required: --network, --beacon-node-urls, --fee-recipient\n",
            {},
            [],
            id="No arguments provided",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node-1:5052,http://beacon-node-2:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {
                "beacon_node_urls": [
                    "http://beacon-node-1:5052",
                    "http://beacon-node-2:5052",
                ],
                "attestation_consensus_threshold": 2,
            },
            [
                "beacon_node_urls: http://beacon-node-1:5052,http://beacon-node-2:5052",
                "attestation_consensus_threshold: 2",
            ],
            id="--beacon-node-urls valid input - multiple values",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=   ",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            "Not enough Beacon node URLs provided",
            {},
            [],
            id="--beacon-node-urls invalid input - empty string",
        ),
        pytest.param(
            [
                "--network=sepolia",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            "argument --network: invalid choice: 'sepolia'",
            {},
            [],
            id="--network invalid input - unsupported network",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node-1:5052,http://beacon-node-2:5052,http://beacon-node-1:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            "Beacon node URLs must have unique values",
            {},
            [],
            id="--beacon-node-urls invalid input - duplicate values",
        ),
        pytest.param(
            [
                *MINIMUM_ARG_LIST,
                "--beacon-node-urls=http://BEACON-NODE:5052,http://beacon-node:5052/",
            ],
            "Beacon node URLs must have unique normalized host/port identities",
            {},
            [],
            id="--beacon-node-urls invalid input - duplicate normalized identity",
        ),
        pytest.param(
            [
                *MINIMUM_ARG_LIST,
                "--beacon-node-urls-proposal=http://beacon-node,http://beacon-node:80",
            ],
            "Proposal beacon node URLs must have unique normalized host/port identities",
            {},
            [],
            id="--beacon-node-urls-proposal invalid input - duplicate normalized identity",
        ),
        pytest.param(
            [
                *MINIMUM_ARG_LIST,
                "--beacon-node-urls=http://beacon-node:5052,http://beacon-node:5053",
                "--beacon-node-urls-proposal=http://beacon-node:5052,http://beacon-node:5053",
            ],
            None,
            {
                "beacon_node_urls": [
                    "http://beacon-node:5052",
                    "http://beacon-node:5053",
                ],
                "beacon_node_urls_proposal": [
                    "http://beacon-node:5052",
                    "http://beacon-node:5053",
                ],
                "attestation_consensus_threshold": 2,
            },
            [],
            id="Beacon node URLs valid input - same-host-different-ports",
        ),
        pytest.param(
            [
                "--beacon-node-urls-proposal=http://beacon-node-prop:5052",
                *MINIMUM_ARG_LIST,
            ],
            None,
            {
                "beacon_node_urls": ["http://beacon-node:5052"],
                "beacon_node_urls_proposal": ["http://beacon-node-prop:5052"],
            },
            [
                "beacon_node_urls: http://beacon-node:5052",
                "beacon_node_urls_proposal: http://beacon-node-prop:5052",
            ],
            id="--beacon-node-urls-proposal",
        ),
        pytest.param(
            [
                "--beacon-node-urls-proposal=http://beacon-node-1:5052,http://beacon-node-1:5052",
                *MINIMUM_ARG_LIST,
            ],
            "Proposal beacon node URLs must have unique values",
            {},
            [],
            id="--beacon-node-urls-proposal invalid input - duplicate netloc value",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node-1:5052,http://beacon-node-2:5052,http://beacon-node-3:5052",
                "--attestation-consensus-threshold=3",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {
                "attestation_consensus_threshold": 3,
            },
            [
                "attestation_consensus_threshold: 3",
            ],
            id="--attestation-consensus-threshold override",
        ),
        pytest.param(
            ["--attestation-consensus-threshold=asd", *MINIMUM_ARG_LIST],
            "argument --attestation-consensus-threshold: invalid int value",
            {},
            [],
            id="--attestation-consensus-threshold invalid input - string instead of int",
        ),
        pytest.param(
            ["--attestation-consensus-threshold=2", *MINIMUM_ARG_LIST],
            "argument --attestation-consensus-threshold: Cannot exceed the number of beacon nodes (1)",
            {},
            [],
            id="--attestation-consensus-threshold invalid input - threshold impossible to reach",
        ),
        pytest.param(
            ["--attestation-consensus-threshold=0", *MINIMUM_ARG_LIST],
            "argument --attestation-consensus-threshold: Expected an integer >= 1",
            {},
            [],
            id="--attestation-consensus-threshold invalid input - 0",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c",
            ],
            "Invalid fee recipient: 0x1c6c",
            {},
            [],
            id="--fee-recipient invalid input - wrong length",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            "Invalid fee recipient: 1c6c9654",
            {},
            [],
            id="--fee-recipient invalid input - no 0x prefix",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0xGGGG96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            "Invalid fee recipient: 0xGGGG96549debfc6aaec7631051b84ce9a6e11ad2",
            {},
            [],
            id="--fee-recipient invalid input - non-hex character",
        ),
        pytest.param(
            ["--data-dir=data", *MINIMUM_ARG_LIST],
            None,
            {"data_dir": "data"},
            ["data_dir: data"],
            id="--data-dir - relative path",
        ),
        pytest.param(
            [
                "--data-dir=/tmp/data",
                "--keymanager-api-token-file-path=",
                *MINIMUM_ARG_LIST,
            ],
            None,
            {
                "data_dir": "/tmp/data",
                "keymanager_api_token_file_path": Path(
                    "/tmp/data/keymanager-api-token.txt"
                ),
            },
            ["data_dir: /tmp/data"],
            id="--data-dir - absolute path with empty token path",
        ),
        pytest.param(
            ["--graffiti=short", *MINIMUM_ARG_LIST],
            None,
            {"graffiti": b"short".ljust(32, b"\x00")},
            ["graffiti: short"],
            id="--graffiti valid input",
        ),
        pytest.param(
            ["--graffiti=🐟 💰 ❓", *MINIMUM_ARG_LIST],
            None,
            {"graffiti": "🐟 💰 ❓".encode().ljust(32, b"\x00")},
            ["graffiti: 🐟 💰 ❓"],
            id="--graffiti valid input - emoji",
        ),
        pytest.param(
            [
                "--graffiti=waaaaaaaay_toooooo_loooooooooooooooooong",
                *MINIMUM_ARG_LIST,
            ],
            "Encoded graffiti exceeds the maximum length of 32 bytes",
            {},
            [],
            id="--graffiti invalid input - too long",
        ),
        pytest.param(
            ["--gas-limit=1000000", *MINIMUM_ARG_LIST],
            None,
            {"gas_limit": 1_000_000},
            ["gas_limit: 1000000"],
            id="--gas-limit valid input",
        ),
        pytest.param(
            [
                "--network=mainnet",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {"gas_limit": None},
            [],
            id="--gas-limit default value Ethereum Mainnet",
        ),
        pytest.param(
            [
                "--network=gnosis",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {"gas_limit": None},
            [],
            id="--gas-limit default value Gnosis Chain",
        ),
        pytest.param(
            [
                "--network=hoodi",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {"gas_limit": None},
            [],
            id="--gas-limit default value Hoodi testnet",
        ),
        pytest.param(
            [
                "--network=chiado",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {"gas_limit": None},
            [],
            id="--gas-limit default value Chiado testnet",
        ),
        pytest.param(
            [
                *MINIMUM_ARG_LIST,
                "--gas-limit=1",
                "--metrics-port=0",
                "--keymanager-api-port=65535",
                "--builder-boost-factor=0",
                "--builder-min-bid=0",
                "--builder-max-execution-payment=0",
            ],
            None,
            {
                "gas_limit": 1,
                "metrics_port": 0,
                "keymanager_api_port": 65535,
                "builder_boost_factor": 0,
                "builder_min_bid": 0,
                "builder_max_execution_payment": 0,
            },
            [],
            id="valid numeric boundaries",
        ),
        pytest.param(
            ["--gas-limit=two", *MINIMUM_ARG_LIST],
            "--gas-limit: invalid int value: 'two'",
            {},
            [],
            id="--gas-limit invalid input - not a number",
        ),
        pytest.param(
            [
                "--network=custom",
                "--network-custom-config-path=/path/to/config.yaml",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
            ],
            None,
            {
                "network": Network.CUSTOM,
                "network_custom_config_path": "/path/to/config.yaml",
            },
            [
                "network: Network.CUSTOM",
                "network_custom_config_path: /path/to/config.yaml",
            ],
            id="--network-custom-config-path",
        ),
        pytest.param(
            [
                "--network=mainnet",
                "--remote-signer-url=http://signer:9000",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
                "--enable-keymanager-api",
            ],
            "argument --enable-keymanager-api: not allowed with argument --remote-signer-url",
            {},
            [],
            id="Mutually exclusive group - key source",
        ),
        pytest.param(
            [
                "--network=mainnet",
                "--beacon-node-urls=http://beacon-node:5052",
                "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
                "--enable-keymanager-api",
            ],
            None,
            {
                "enable_keymanager_api": True,
                "keymanager_api_token_file_path": Path(
                    "/vero/data/keymanager-api-token.txt"
                ),
            },
            [
                "enable_keymanager_api: True",
                "keymanager_api_token_file_path: /vero/data/keymanager-api-token.txt",
            ],
            id="--enable-keymanager-api (no --remote-signer-url)",
        ),
        pytest.param(
            ["--log-level=DEBUG", *MINIMUM_ARG_LIST],
            None,
            {
                "log_level": logging.DEBUG,
            },
            [
                "log_level: DEBUG",
            ],
            id="--log-level override",
        ),
    ],
)
def test_parse_cli_args(
    list_of_args: list[str],
    expected_error_message: str | None,
    expected_attr_values: dict[str, Any],
    expected_log_messages: list[str],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture,  # type: ignore[type-arg]
) -> None:
    if expected_error_message:
        with pytest.raises(SystemExit):
            parse_cli_args(list_of_args)
        captured = capsys.readouterr()
        assert expected_error_message in captured.err
    else:
        parsed_args = parse_cli_args(list_of_args)
        log_cli_arg_values(parsed_args)
        for attr_name, attr_value in expected_attr_values.items():
            assert getattr(parsed_args, attr_name) == attr_value

    for log_message in expected_log_messages:
        assert log_message in caplog.messages


@pytest.mark.parametrize(
    "fragment",
    ["", "auth_data=0x1234", "0x", "0x1", "0xgg", "0x12 34", "0x" + "ab" * 4097],
)
def test_invalid_builder_auth_data(
    fragment: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        parse_cli_args(
            [*MINIMUM_ARG_LIST, f"--builder-urls=https://builder.example#{fragment}"]
        )
    assert exc_info.value.code == 2
    assert "Builder URL auth_data must be 0x-prefixed hex" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flag", "value", "message"),
    [
        ("--fee-recipient", "0x" + "ab" * 19 + "  ", "Invalid fee recipient"),
        ("--remote-signer-url", "signer", "Invalid URL"),
        ("--remote-signer-url", "http://[node", "Invalid IPv6 URL"),
        ("--beacon-node-urls", "http://node:abc", "Invalid URL: port"),
        ("--beacon-node-urls", "node", "Invalid URL"),
        ("--beacon-node-urls-proposal", "node", "Invalid URL"),
        ("--builder-urls", "builder", "Invalid URL"),
        ("--timeout-beacon-node-connect-ms", "0", "Expected an integer >= 1"),
        ("--timeout-beacon-node-connect-ms", "-1", "Expected an integer >= 1"),
        ("--timeout-beacon-node-connect-ms", "1.5", "invalid int value"),
        ("--timeout-beacon-node-connect-ms", "nan", "invalid int value"),
        ("--gas-limit", "0", "Expected an integer >= 1"),
        ("--builder-boost-factor", "-1", "Expected an integer >= 0"),
        ("--builder-min-bid", "-1", "Expected an integer >= 0"),
        ("--builder-max-execution-payment", "-1", "Expected an integer >= 0"),
        ("--metrics-port", "65536", "Expected an integer between 0 and 65535"),
        ("--keymanager-api-port", "-1", "Expected an integer between 0 and 65535"),
    ],
)
def test_invalid_argument(
    flag: str, value: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        parse_cli_args([*MINIMUM_ARG_LIST, f"{flag}={value}"])
    assert exc.value.code == 2
    assert f"argument {flag}: {message}" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flag", "request_ms", "head_match_ms"),
    [
        ("--timeout-beacon-node-attestation-data-ms=800", 800, 500),
        ("--timeout-beacon-node-attestation-data-head-match-ms=900", 500, 900),
    ],
)
def test_independent_attestation_timeouts(
    flag: str, request_ms: int, head_match_ms: int
) -> None:
    timeouts = parse_cli_args([*MINIMUM_ARG_LIST, flag]).timeouts
    assert timeouts.beacon_node_attestation_data_ms == request_ms
    assert timeouts.beacon_node_attestation_data_head_match_ms == head_match_ms


def test_parse_cli_args_full_set() -> None:
    list_of_args = [
        "--network=custom",
        "--network-custom-config-path=/path/to/config.yaml",
        "--remote-signer-url=http://signer:9000",
        "--beacon-node-urls=http://beacon-node:5052",
        "--beacon-node-urls-proposal=http://beacon-node-prop:5052",
        "--timeout-beacon-node-connect-ms=1201",
        "--timeout-beacon-node-request-ms=1202",
        "--timeout-beacon-node-init-ms=1203",
        "--timeout-beacon-node-event-stream-ms=1204",
        "--timeout-beacon-node-block-root-ms=1205",
        "--timeout-beacon-node-attestation-data-ms=1206",
        "--timeout-beacon-node-attestation-data-head-match-ms=1207",
        "--timeout-beacon-node-checkpoint-confirmation-ms=1208",
        "--timeout-beacon-node-block-production-soft-ms=1213",
        "--timeout-beacon-node-block-publication-ms=1214",
        "--timeout-remote-signer-low-priority-ms=1215",
        "--timeout-remote-signer-high-priority-ms=1216",
        "--timeout-remote-signer-healthcheck-ms=1217",
        "--attestation-consensus-threshold=1",
        "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
        "--data-dir=/tmp/vero",
        "--graffiti=test-graffiti",
        "--gas-limit=31000000",
        "--use-external-builder",
        "--builder-urls=https://builder-1#0xABcd,https://builder-2",
        "--builder-boost-factor=80",
        "--builder-min-bid=123",
        "--builder-max-execution-payment=456",
        "--enable-doppelganger-detection",
        "--keymanager-api-token-file-path=/tmp/vero/token.txt",
        "--keymanager-api-address=3.3.3.3",
        "--keymanager-api-port=3333",
        "--metrics-address=1.2.3.4",
        "--metrics-port=4321",
        "--log-level=DEBUG",
        "--ignore-spec-mismatch",
        "--stateless-block-proposal",
        "--force-json-wire-format",
        "----DANGER----disable-slashing-detection",
    ]
    expected_attr_values = {
        "network": Network.CUSTOM,
        "network_custom_config_path": "/path/to/config.yaml",
        "remote_signer_url": "http://signer:9000",
        "beacon_node_urls": ["http://beacon-node:5052"],
        "beacon_node_urls_proposal": ["http://beacon-node-prop:5052"],
        "timeout_beacon_node_connect_ms": 1201,
        "timeout_beacon_node_request_ms": 1202,
        "timeout_beacon_node_init_ms": 1203,
        "timeout_beacon_node_event_stream_ms": 1204,
        "timeout_beacon_node_block_root_ms": 1205,
        "timeout_beacon_node_attestation_data_ms": 1206,
        "timeout_beacon_node_attestation_data_head_match_ms": 1207,
        "timeout_beacon_node_checkpoint_confirmation_ms": 1208,
        "timeout_beacon_node_block_production_soft_ms": 1213,
        "timeout_beacon_node_block_publication_ms": 1214,
        "timeout_remote_signer_low_priority_ms": 1215,
        "timeout_remote_signer_high_priority_ms": 1216,
        "timeout_remote_signer_healthcheck_ms": 1217,
        "attestation_consensus_threshold": 1,
        "fee_recipient": "0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
        "data_dir": "/tmp/vero",
        "graffiti": b"test-graffiti".ljust(32, b"\x00"),
        "gas_limit": 31_000_000,
        "use_external_builder": True,
        "builder_urls": ["https://builder-1#0xABcd", "https://builder-2"],
        "builder_boost_factor": 80,
        "builder_min_bid": 123,
        "builder_max_execution_payment": 456,
        "enable_doppelganger_detection": True,
        "enable_keymanager_api": False,
        "keymanager_api_token_file_path": Path("/tmp/vero/token.txt"),
        "keymanager_api_address": "3.3.3.3",
        "keymanager_api_port": 3333,
        "metrics_address": "1.2.3.4",
        "metrics_port": 4321,
        "log_level": logging.DEBUG,
        "ignore_spec_mismatch": True,
        "stateless_block_proposal": True,
        "force_json_wire_format": True,
        "disable_slashing_detection": True,
    }

    # Ensure the list is not missing any possible arguments
    arg_names = []
    for arg in list_of_args:
        if "=" in arg:
            arg_name, _ = arg.split("=", 1)
            arg_names.append(arg_name)
        else:
            arg_names.append(arg)

    parsed_args = parse_cli_args(list_of_args)

    for action in get_parser()._actions:
        # Ignoring missing --enable-keymanager-api flag since it's
        # mutually exclusive with --remote-signer-url
        if action.dest in ("help", "enable_keymanager_api"):
            continue

        assert all(os in arg_names for os in action.option_strings), (
            f"Missing flag: {action.option_strings}"
        )

        if action.dest.startswith("timeout_"):
            assert (
                getattr(parsed_args.timeouts, action.dest.removeprefix("timeout_"))
                == expected_attr_values[action.dest]
            )
            continue
        assert getattr(parsed_args, action.dest) == expected_attr_values[action.dest]


def test_parse_cli_args_minimal_set_with_defaults() -> None:
    list_of_args = [
        "--network=mainnet",
        "--remote-signer-url=http://signer:9000",
        "--beacon-node-urls=http://beacon-node:5052",
        "--fee-recipient=0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
    ]
    expected_result = CLIArgs(
        network=Network.MAINNET,
        network_custom_config_path=None,
        remote_signer_url="http://signer:9000",
        beacon_node_urls=["http://beacon-node:5052"],
        beacon_node_urls_proposal=[],
        attestation_consensus_threshold=1,
        fee_recipient="0x1c6c96549debfc6aaec7631051b84ce9a6e11ad2",
        data_dir="/vero/data",
        graffiti=encode_graffiti("Vero v0.0.0-dev"),
        gas_limit=None,
        use_external_builder=False,
        builder_urls=[],
        builder_boost_factor=90,
        builder_min_bid=0,
        builder_max_execution_payment=0,
        enable_doppelganger_detection=False,
        enable_keymanager_api=False,
        keymanager_api_token_file_path=Path("/vero/data") / "keymanager-api-token.txt",
        keymanager_api_address="localhost",
        keymanager_api_port=8001,
        metrics_address="localhost",
        metrics_port=8000,
        log_level=logging.INFO,
        ignore_spec_mismatch=False,
        stateless_block_proposal=False,
        force_json_wire_format=False,
        disable_slashing_detection=False,
    )

    parsed = parse_cli_args(list_of_args)
    for attr_name in dir(expected_result):
        if attr_name.startswith("__"):
            continue
        assert getattr(parsed, attr_name) == getattr(expected_result, attr_name)
    assert parsed == expected_result
