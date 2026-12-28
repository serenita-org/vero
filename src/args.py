import argparse
import logging
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlparse

import msgspec
from yarl import URL

from observability import get_service_version
from spec.configs import Network
from spec.utils import decode_graffiti, encode_graffiti


class Timeouts(msgspec.Struct, frozen=True, kw_only=True):
    beacon_node_connect_ms: int = 1000
    beacon_node_request_ms: int = 10000
    beacon_node_init_ms: int = 300000
    beacon_node_event_stream_ms: int = 60000
    beacon_node_block_root_ms: int = 1000
    beacon_node_attestation_data_ms: int = 500
    beacon_node_attestation_data_head_match_ms: int = 500
    beacon_node_checkpoint_confirmation_ms: int = 1000
    beacon_node_block_production_soft_ms: int | None = None
    beacon_node_block_publication_ms: int = 1000
    remote_signer_low_priority_ms: int = 10000
    remote_signer_high_priority_ms: int = 5000
    remote_signer_healthcheck_ms: int = 1000


class CLIArgs(msgspec.Struct, kw_only=True):
    network: Network
    network_custom_config_path: str | None
    remote_signer_url: str | None
    beacon_node_urls: list[str]
    beacon_node_urls_proposal: list[str]
    timeouts: Timeouts = Timeouts()
    attestation_consensus_threshold: int
    fee_recipient: str
    data_dir: str
    graffiti: bytes
    gas_limit: int | None
    use_external_builder: bool
    builder_urls: list[str]
    builder_boost_factor: int
    builder_min_bid: int
    builder_max_execution_payment: int
    enable_doppelganger_detection: bool
    enable_keymanager_api: bool
    keymanager_api_token_file_path: Path
    keymanager_api_address: str
    keymanager_api_port: int
    metrics_address: str
    metrics_port: int
    log_level: int
    ignore_spec_mismatch: bool
    force_json_wire_format: bool
    disable_slashing_detection: bool


def _positive_timeout_ms(value: str) -> int:
    timeout = int(value)
    if timeout <= 0:
        raise argparse.ArgumentTypeError(
            "Timeout must be a positive number of milliseconds"
        )
    return timeout


def _validate_url(url: str) -> str:
    parsed = urlparse(url)
    if not (parsed.scheme and parsed.netloc):
        raise ValueError(f"Invalid URL: {url}")
    return url


def split_builder_url(url: str) -> tuple[str, str | None]:
    base_url, separator, auth_data = url.partition("#")
    if not separator:
        return base_url, None
    if re.fullmatch(r"0x(?:[0-9a-fA-F]{2}){1,4096}", auth_data) is None:
        raise ValueError(
            "Builder URL auth_data must be 0x-prefixed hex encoding 1 to 4096 bytes"
        )
    return base_url, auth_data.lower()


def _validate_comma_separated_strings(
    input_string: str, entity_name: str, min_values_required: int = 0
) -> list[str]:
    items = [item.strip() for item in input_string.split(",") if item.strip()]
    if len(items) < min_values_required:
        raise ValueError(f"Not enough {entity_name}s provided")
    if len(items) != len(set(items)):
        raise ValueError(f"{entity_name}s must have unique values: {items}")
    return items


def _validate_unique_beacon_node_identities(urls: list[str], entity_name: str) -> None:
    identities = {URL(url).host_port_subcomponent for url in urls}
    if len(identities) != len(urls):
        raise ValueError(
            f"{entity_name} must have unique normalized host/port identities"
        )


def _process_attestation_consensus_threshold(
    value: int | None, beacon_node_urls: list[str]
) -> int:
    if value is None:
        # If no value provided, default to a majority of beacon nodes
        return len(beacon_node_urls) // 2 + 1

    if value <= 0:
        raise ValueError(f"Invalid value for attestation_consensus_threshold: {value}")

    if len(beacon_node_urls) < value:
        raise ValueError(
            f"Invalid value for attestation_consensus_threshold ({value})"
            f" with {len(beacon_node_urls)} beacon node(s)"
        )

    return value


def _process_fee_recipient(input_string: str) -> str:
    _fee_recipient_byte_length = 20

    if (
        not input_string.startswith("0x")
        or len(input_string) != 2 + 2 * _fee_recipient_byte_length
    ):
        raise ValueError(f"Invalid fee recipient: {input_string}")

    try:
        _ = bytes.fromhex(input_string[2:])
    except ValueError as e:
        raise ValueError(f"Invalid fee recipient {input_string}: {e!r}") from e
    else:
        return input_string.lower()


def get_default_gas_limit(network: Network) -> int:
    _defaults = {
        Network.MAINNET: 60_000_000,
        Network.GNOSIS: 17_000_000,
        Network.HOODI: 60_000_000,
        Network.CHIADO: 17_000_000,
        Network.CUSTOM: 100_000_000,
    }

    return _defaults[network]


def log_cli_arg_values(validated_args: CLIArgs) -> None:
    logger = logging.getLogger(__name__)

    for action in get_parser()._actions:  # noqa: SLF001
        if action.dest == "help":
            continue

        if action.dest.startswith("timeout_"):
            validated_arg_value = getattr(
                validated_args.timeouts, action.dest.removeprefix("timeout_")
            )
        else:
            validated_arg_value = getattr(
                validated_args, action.dest.removeprefix("DANGER____")
            )
        if isinstance(validated_arg_value, list):
            validated_arg_value = ",".join(validated_arg_value)
        elif action.dest == "graffiti":
            validated_arg_value = decode_graffiti(validated_arg_value)
        elif action.dest == "log_level":
            validated_arg_value = logging.getLevelName(validated_arg_value)

        if action.default != validated_arg_value:
            logger.info(f"{action.dest}: {validated_arg_value}")


def get_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="Vero", description="Vero validator client.")

    mutually_exclusive_group_key_source = parser.add_mutually_exclusive_group(
        required=True
    )

    _network_choices = [e.value for e in list(Network) if e != Network._TESTS]  # noqa: SLF001
    parser.add_argument(
        "--network",
        type=str,
        required=True,
        choices=_network_choices,
        help="The network to use. `custom` is a special case where Vero loads the network spec from the file specified using `--network-custom-config-path`",
    )
    parser.add_argument(
        "--network-custom-config-path",
        type=str,
        required=False,
        default=None,
        help="Path to a custom network configuration file from which to load the network specs.",
    )
    mutually_exclusive_group_key_source.add_argument(
        "--remote-signer-url",
        type=str,
        required=False,
        help="URL of the remote signer.",
    )
    parser.add_argument(
        "--beacon-node-urls",
        type=str,
        required=True,
        help="A comma-separated list of beacon node URLs.",
    )
    parser.add_argument(
        "--beacon-node-urls-proposal",
        type=str,
        required=False,
        default="",
        help="A comma-separated list of beacon node URLs to exclusively use for block proposals.",
    )
    parser.add_argument(
        "--attestation-consensus-threshold",
        type=int,
        required=False,
        default=None,
        help="Specify the required number of beacon nodes that need to agree on the attestation data before the validators proceed to attest. Defaults to a majority of beacon nodes (>50%%) agreeing.",
    )
    parser.add_argument(
        "--fee-recipient",
        type=str,
        required=True,
        help="The fee recipient address to use during block proposals.",
    )
    parser.add_argument(
        "--data-dir",
        type=str,
        required=False,
        default="/vero/data",
        help="The directory to use for storing persistent data. Defaults to /vero/data .",
    )
    parser.add_argument(
        "--graffiti",
        type=str,
        required=False,
        default=f"Vero {get_service_version()}",
        help="The graffiti string to use during block proposals. Defaults to 'Vero <version>'.",
    )
    parser.add_argument(
        "--gas-limit",
        type=int,
        required=False,
        default=None,
        help="The gas limit preference for validator registrations and proposer preferences. Defaults to the active gas limit schedule after Gloas, or the network default. See the docs for more details.",
    )
    # TODO [post-Gloas] remove this flag
    parser.add_argument(
        "--use-external-builder",
        action="store_true",
        help="Provide this flag to submit validator registrations to external builders.",
    )
    parser.add_argument(
        "--builder-urls",
        type=str,
        required=False,
        default="",
        help="A comma-separated list of external builder URLs. Append #0x followed by hex bytes to override a builder's auth data.",
    )
    parser.add_argument(
        "--builder-boost-factor",
        type=int,
        required=False,
        default=90,
        help="A percentage multiplier applied to externally built blocks when comparing their value to locally built blocks. The externally built block is only chosen if its value, post-multiplication, is higher than the locally built block's value. Defaults to 90.",
    )
    parser.add_argument(
        "--builder-min-bid",
        type=int,
        required=False,
        default=0,
        help="The minimum value of a builder bid required to be included. In GWei. Defaults to 0.",
    )
    parser.add_argument(
        "--builder-max-execution-payment",
        type=int,
        required=False,
        default=0,
        help="The maximum allowed value of a trusted payment from an external builder bid. In GWei. Defaults to 0.",
    )
    parser.add_argument(
        "--enable-doppelganger-detection",
        action="store_true",
        help="Enables doppelganger detection.",
    )
    mutually_exclusive_group_key_source.add_argument(
        "--enable-keymanager-api",
        action="store_true",
        help="Enables the Keymanager API.",
    )
    parser.add_argument(
        "--keymanager-api-token-file-path",
        type=str,
        required=False,
        default=None,
        help="Path to a file containing the bearer token used for Keymanager API authentication. If none is provided, a file called 'keymanager-api-token.txt' will be created in Vero's data directory.",
    )
    parser.add_argument(
        "--keymanager-api-address",
        type=str,
        required=False,
        default="localhost",
        help="The Keymanager API server listen address. Defaults to localhost.",
    )
    parser.add_argument(
        "--keymanager-api-port",
        type=int,
        required=False,
        default=8001,
        help="The Keymanager API server port number. Defaults to 8001.",
    )
    parser.add_argument(
        "--metrics-address",
        type=str,
        required=False,
        default="localhost",
        help="The metrics server listen address. Defaults to localhost.",
    )
    parser.add_argument(
        "--metrics-port",
        type=int,
        required=False,
        default=8000,
        help="The metrics server port number. Defaults to 8000.",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=logging.getLevelNamesMapping().keys(),
        help="The logging level to use. Defaults to INFO.",
    )
    parser.add_argument(
        "--ignore-spec-mismatch",
        action="store_true",
        help="""
        Ignores a mismatch between spec values returned by a beacon node and
        spec values included in Vero (which normally prevents such beacon nodes
        from being used).

        This flag can be used when a beacon node does not yet support new spec
        values (e.g. for upcoming network upgrades).
        """,
    )
    parser.add_argument(
        "--force-json-wire-format",
        action="store_true",
        help="""
        Forces Vero to use JSON encoding in Beacon API requests.

        JSON is less performant but can make debugging issues easier.
        """,
    )
    parser.add_argument(
        "----DANGER----disable-slashing-detection",
        action="store_true",
        help="[DANGEROUS] Disables Vero's proactive slashing detection.",
    )
    group = parser.add_argument_group(
        "Timeouts",
        "Specify positive integers in milliseconds. See "
        "https://vero.docs.serenita.io/reference/cli_reference/#timeouts",
    )
    defaults = Timeouts()
    descriptions = {
        "beacon_node_connect_ms": "New beacon node connection.",
        "beacon_node_request_ms": "Total time for requests without a specific timeout.",
        "beacon_node_init_ms": "Beacon node initialization.",
        "beacon_node_event_stream_ms": "Event stream inactivity.",
        "beacon_node_block_root_ms": "Head block root lookup for sync committee duties.",
        "beacon_node_attestation_data_ms": "Each attestation data request.",
        "beacon_node_attestation_data_head_match_ms": "Finding attestation data matching the head event, including retries.",
        "beacon_node_checkpoint_confirmation_ms": "Confirming source and target checkpoints, including retries.",
        "beacon_node_block_production_soft_ms": "Time from slot start to compare block values. Defaults to half the pre-Gloas attestation deadline.",
        "beacon_node_block_publication_ms": "Wait for self-built Gloas block publication before fetching the payload envelope.",
        "remote_signer_low_priority_ms": "Public key retrieval and low-priority signing.",
        "remote_signer_high_priority_ms": "Block, RANDAO, attestation and sync committee message signing.",
        "remote_signer_healthcheck_ms": "Remote signer health check.",
    }
    for name in Timeouts.__struct_fields__:
        default = getattr(defaults, name)
        description = descriptions[name]
        if default is not None:
            description += " Default %(default)s ms."
        group.add_argument(
            f"--timeout-{name.replace('_', '-')}",
            type=_positive_timeout_ms,
            default=default,
            metavar="MS",
            help=description,
        )
    return parser


def parse_cli_args(args: Sequence[str]) -> CLIArgs:
    if args == ["--version"]:
        from observability import get_service_version

        print(f"Vero {get_service_version()}")  # noqa: T201
        raise SystemExit(0)

    parser = get_parser()
    parsed_args = parser.parse_args(args=args)

    try:
        # Process and validate parsed args
        beacon_node_urls = [
            _validate_url(url)
            for url in _validate_comma_separated_strings(
                input_string=parsed_args.beacon_node_urls,
                entity_name="Beacon node URL",
                min_values_required=1,
            )
        ]
        _validate_unique_beacon_node_identities(beacon_node_urls, "Beacon node URLs")
        beacon_node_urls_proposal = [
            _validate_url(url)
            for url in _validate_comma_separated_strings(
                input_string=parsed_args.beacon_node_urls_proposal,
                entity_name="Proposal beacon node URL",
                min_values_required=0,
            )
        ]
        _validate_unique_beacon_node_identities(
            beacon_node_urls_proposal, "Proposal beacon node URLs"
        )

        builder_urls = _validate_comma_separated_strings(
            input_string=parsed_args.builder_urls,
            entity_name="Builder URL",
        )
        for builder_url in builder_urls:
            base_url, _ = split_builder_url(builder_url)
            _validate_url(base_url)

        network = Network(parsed_args.network)

        keymanager_api_token_file_path = (
            parsed_args.keymanager_api_token_file_path
            or Path(parsed_args.data_dir) / "keymanager-api-token.txt"
        )

        validated_args = CLIArgs(
            network=network,
            network_custom_config_path=parsed_args.network_custom_config_path,
            remote_signer_url=_validate_url(parsed_args.remote_signer_url)
            if parsed_args.remote_signer_url is not None
            else None,
            beacon_node_urls=beacon_node_urls,
            beacon_node_urls_proposal=beacon_node_urls_proposal,
            timeouts=Timeouts(
                **{
                    name: getattr(parsed_args, f"timeout_{name}")
                    for name in Timeouts.__struct_fields__
                }
            ),
            attestation_consensus_threshold=_process_attestation_consensus_threshold(
                value=parsed_args.attestation_consensus_threshold,
                beacon_node_urls=beacon_node_urls,
            ),
            fee_recipient=_process_fee_recipient(parsed_args.fee_recipient),
            data_dir=parsed_args.data_dir,
            graffiti=encode_graffiti(parsed_args.graffiti),
            gas_limit=parsed_args.gas_limit,
            use_external_builder=parsed_args.use_external_builder,
            builder_urls=builder_urls,
            builder_boost_factor=parsed_args.builder_boost_factor,
            builder_min_bid=parsed_args.builder_min_bid,
            builder_max_execution_payment=parsed_args.builder_max_execution_payment,
            enable_doppelganger_detection=parsed_args.enable_doppelganger_detection,
            enable_keymanager_api=parsed_args.enable_keymanager_api,
            keymanager_api_token_file_path=Path(keymanager_api_token_file_path),
            keymanager_api_address=parsed_args.keymanager_api_address,
            keymanager_api_port=parsed_args.keymanager_api_port,
            metrics_address=parsed_args.metrics_address,
            metrics_port=parsed_args.metrics_port,
            log_level=logging.getLevelName(parsed_args.log_level),
            ignore_spec_mismatch=parsed_args.ignore_spec_mismatch,
            force_json_wire_format=parsed_args.force_json_wire_format,
            disable_slashing_detection=parsed_args.DANGER____disable_slashing_detection,
        )
    except ValueError as e:
        parser.print_usage(sys.stderr)
        sys.stderr.write(repr(e))
        raise SystemExit(2) from e
    else:
        # For test_parse_cli_args
        if "pytest" in sys.modules:
            log_cli_arg_values(validated_args)

        return validated_args
