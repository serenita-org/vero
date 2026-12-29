import argparse
import logging
import re
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from urllib.parse import urlparse

import msgspec
from yarl import URL

from observability import get_service_version
from spec.configs import Network
from spec.utils import decode_graffiti, encode_graffiti, split_builder_url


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
    stateless_block_proposal: bool
    force_json_wire_format: bool
    disable_slashing_detection: bool


def _parse_value[T](parse: Callable[[str], T], value: str) -> T:
    """Preserve errors from shared parsers in argparse's output."""
    try:
        return parse(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _integer(minimum: int, maximum: int | None = None) -> Callable[[str], int]:
    def convert(value: str) -> int:
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from exc
        if number < minimum or (maximum is not None and number > maximum):
            expected = (
                f">= {minimum}"
                if maximum is None
                else f"between {minimum} and {maximum}"
            )
            raise argparse.ArgumentTypeError(f"Expected an integer {expected}")
        return number

    return convert


def _validate_url(url: str) -> str:
    parsed = _parse_value(urlparse, url)
    if not (parsed.scheme and parsed.netloc):
        raise argparse.ArgumentTypeError(f"Invalid URL: {url}")
    return url


def _parse_urls(value: str, entity: str) -> list[str]:
    urls = [item.strip() for item in value.split(",") if item.strip()]
    if len(urls) != len(set(urls)):
        raise argparse.ArgumentTypeError(f"{entity} must have unique values: {urls}")
    return [_validate_url(url) for url in urls]


def _parse_beacon_node_urls(value: str, *, proposal: bool = False) -> list[str]:
    entity = "Proposal beacon node URLs" if proposal else "Beacon node URLs"
    urls = _parse_urls(value, entity)
    if not proposal and not urls:
        raise argparse.ArgumentTypeError("Not enough Beacon node URLs provided")
    identities = {_parse_value(URL, url).host_port_subcomponent for url in urls}
    if len(identities) != len(urls):
        raise argparse.ArgumentTypeError(
            f"{entity} must have unique normalized host/port identities"
        )
    return urls


def _parse_builder_urls(value: str) -> list[str]:
    urls = _parse_urls(value, "Builder URLs")
    for url in urls:
        _parse_value(split_builder_url, url)  # Validate the optional auth data.
    return urls


def _fee_recipient(value: str) -> str:
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        raise argparse.ArgumentTypeError(f"Invalid fee recipient: {value}")
    return value.lower()


def log_cli_arg_values(args: CLIArgs) -> None:
    logger = logging.getLogger(__name__)
    for action in get_parser()._actions:  # noqa: SLF001
        name = action.dest
        if name == "help":
            continue
        if name.startswith("timeout_"):
            value = getattr(args.timeouts, name.removeprefix("timeout_"))
        else:
            value = getattr(args, name)

        if isinstance(value, list):
            value = ",".join(value)
        elif name == "graffiti":
            value = decode_graffiti(value)
        elif name == "log_level":
            value = logging.getLevelName(value)

        if value != action.default:
            logger.info(f"{name}: {value}")


def get_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="Vero", description="Vero validator client.")
    key_source = parser.add_mutually_exclusive_group(required=True)
    networks = [n.value for n in Network if n != Network._TESTS]  # noqa: SLF001
    parser.add_argument(
        "--network",
        required=True,
        choices=networks,
        help="The network to use. `custom` is a special case where Vero loads the network spec from the file specified using `--network-custom-config-path`",
    )
    parser.add_argument(
        "--network-custom-config-path",
        required=False,
        metavar="PATH",
        help="Path to a custom network configuration file from which to load the network specs.",
    )
    key_source.add_argument(
        "--remote-signer-url",
        type=_validate_url,
        required=False,
        metavar="URL",
        help="URL of the remote signer.",
    )
    parser.add_argument(
        "--beacon-node-urls",
        type=_parse_beacon_node_urls,
        required=True,
        metavar="URLS",
        help="A comma-separated list of beacon node URLs.",
    )
    parser.add_argument(
        "--beacon-node-urls-proposal",
        type=partial(_parse_beacon_node_urls, proposal=True),
        required=False,
        default="",
        metavar="URLS",
        help="A comma-separated list of beacon node URLs to exclusively use for block proposals.",
    )
    parser.add_argument(
        "--attestation-consensus-threshold",
        type=_integer(minimum=1),
        required=False,
        metavar="COUNT",
        help="Specify the required number of beacon nodes that need to agree on the attestation data before the validators proceed to attest. Defaults to a majority of beacon nodes (>50%%) agreeing.",
    )
    parser.add_argument(
        "--fee-recipient",
        type=_fee_recipient,
        required=True,
        metavar="ADDRESS",
        help="The fee recipient address to use during block proposals.",
    )
    parser.add_argument(
        "--data-dir",
        required=False,
        default="/vero/data",
        metavar="PATH",
        help="The directory to use for storing persistent data. Defaults to /vero/data .",
    )
    parser.add_argument(
        "--graffiti",
        type=partial(_parse_value, encode_graffiti),
        required=False,
        default=f"Vero {get_service_version()}",
        metavar="TEXT",
        help="The graffiti string to use during block proposals. Defaults to 'Vero <version>'.",
    )
    parser.add_argument(
        "--gas-limit",
        type=_integer(minimum=1),
        required=False,
        metavar="GAS",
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
        type=_parse_builder_urls,
        required=False,
        default="",
        metavar="URLS",
        help="A comma-separated list of external builder URLs. Append #0x followed by hex bytes to override a builder's auth data.",
    )
    parser.add_argument(
        "--builder-boost-factor",
        type=_integer(minimum=0),
        required=False,
        default=90,
        metavar="PERCENT",
        help="A percentage multiplier applied to externally built blocks when comparing their value to locally built blocks. The externally built block is only chosen if its value, post-multiplication, is higher than the locally built block's value. Defaults to 90.",
    )
    parser.add_argument(
        "--builder-min-bid",
        type=_integer(minimum=0),
        required=False,
        default=0,
        metavar="GWEI",
        help="The minimum value of a builder bid required to be included. In GWei. Defaults to 0.",
    )
    parser.add_argument(
        "--builder-max-execution-payment",
        type=_integer(minimum=0),
        required=False,
        default=0,
        metavar="GWEI",
        help="The maximum allowed value of a trusted payment from an external builder bid. In GWei. Defaults to 0.",
    )
    parser.add_argument(
        "--enable-doppelganger-detection",
        action="store_true",
        help="Enables doppelganger detection.",
    )
    key_source.add_argument(
        "--enable-keymanager-api",
        action="store_true",
        help="Enables the Keymanager API.",
    )
    parser.add_argument(
        "--keymanager-api-token-file-path",
        type=lambda value: Path(value) if value else None,
        required=False,
        metavar="PATH",
        help="Path to a file containing the bearer token used for Keymanager API authentication. If none is provided, a file called 'keymanager-api-token.txt' will be created in Vero's data directory.",
    )
    parser.add_argument(
        "--keymanager-api-address",
        required=False,
        default="localhost",
        metavar="ADDRESS",
        help="The Keymanager API server listen address. Defaults to localhost.",
    )
    parser.add_argument(
        "--keymanager-api-port",
        type=_integer(minimum=0, maximum=65535),
        required=False,
        default=8001,
        metavar="PORT",
        help="The Keymanager API server port number. Defaults to 8001.",
    )
    parser.add_argument(
        "--metrics-address",
        required=False,
        default="localhost",
        metavar="ADDRESS",
        help="The metrics server listen address. Defaults to localhost.",
    )
    parser.add_argument(
        "--metrics-port",
        type=_integer(minimum=0, maximum=65535),
        required=False,
        default=8000,
        metavar="PORT",
        help="The metrics server port number. Defaults to 8000.",
    )
    parser.add_argument(
        "--log-level",
        required=False,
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
        "--stateless-block-proposal",
        action="store_true",
        help="Request full Gloas block contents so other beacon nodes can publish self-built payloads if the producing node goes offline. This increases bandwidth usage.",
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
        dest="disable_slashing_detection",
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
    for name, description in descriptions.items():
        default = getattr(defaults, name)
        if default is not None:
            description += " Default %(default)s ms."
        group.add_argument(
            f"--timeout-{name.replace('_', '-')}",
            type=_integer(minimum=1),
            required=False,
            default=default,
            metavar="MS",
            help=description,
        )
    return parser


def parse_cli_args(args: Sequence[str]) -> CLIArgs:
    if args == ["--version"]:
        print(f"Vero {get_service_version()}")  # noqa: T201
        raise SystemExit(0)

    parser = get_parser()
    parsed = parser.parse_args(args)
    node_count = len(parsed.beacon_node_urls)
    if parsed.attestation_consensus_threshold is None:
        parsed.attestation_consensus_threshold = node_count // 2 + 1
    elif parsed.attestation_consensus_threshold > node_count:
        parser.error(
            "argument --attestation-consensus-threshold: "
            f"Cannot exceed the number of beacon nodes ({node_count})"
        )

    if parsed.keymanager_api_token_file_path is None:
        parsed.keymanager_api_token_file_path = (
            Path(parsed.data_dir) / "keymanager-api-token.txt"
        )

    parsed.network = Network(parsed.network)
    parsed.log_level = logging.getLevelName(parsed.log_level)
    values = vars(parsed)
    timeouts = Timeouts(
        **{name: values.pop(f"timeout_{name}") for name in Timeouts.__struct_fields__}
    )
    return CLIArgs(timeouts=timeouts, **values)
