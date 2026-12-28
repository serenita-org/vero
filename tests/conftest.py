import asyncio
import datetime as dt
import logging
import random
import time
from collections.abc import AsyncGenerator, Generator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from selectors import BaseSelector, SelectorKey
from unittest import mock

import prometheus_client
import pytest

from args import CLIArgs, _process_attestation_consensus_threshold
from observability import init_observability
from providers import (
    BeaconChain,
    BeaconNode,
    MultiBeaconNode,
    RemoteSigner,
    Keymanager,
    DB,
    SignatureProvider,
    DutyCache,
    Vero,
)
from schemas import SchemaBeaconAPI, SchemaKeymanagerAPI
from schemas.shared import Fork
from schemas.validator import ACTIVE_STATUSES, ValidatorIndexPubkey
from services import ValidatorStatusTrackerService
from spec.base import SpecGloas
from spec.configs import Network
from spec.utils import encode_graffiti

# A few more global fixtures defined separately
from tests.mock_api.base import (
    beacon_node_mocks,
    beacon_node_urls,
    beacon_node_urls_proposal,
    beacon_nodes_by_name,
    proposal_beacon_node_mocks,
)
from tests.mock_api.beacon_node import *
from tests.mock_api.beacon_node import (
    _mocked_beacon_node_endpoints,
)
from tests.mock_api.remote_signer import *
from tests.mock_api.remote_signer import _mocked_remote_signer_endpoints
from tests.beacon_api_spec import BeaconAPISpec


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--beacon-api-spec-path",
        type=Path,
        help="Validate mocked Beacon API requests and responses against this spec",
    )


@pytest.fixture(scope="session")
def beacon_api_spec(pytestconfig: pytest.Config) -> BeaconAPISpec | None:
    spec_path: Path | None = pytestconfig.getoption("--beacon-api-spec-path")
    return BeaconAPISpec(spec_path) if spec_path is not None else None


@pytest.fixture
def enable_keymanager_api(request: pytest.FixtureRequest) -> bool:
    # Default to false if not otherwise requested through indirect parametrization
    return getattr(request, "param", False)


@pytest.fixture
def builder_urls(request: pytest.FixtureRequest) -> list[str]:
    urls: list[str] = getattr(request, "param", [])
    return urls


@pytest.fixture
def cli_args(
    remote_signer_url: str,
    beacon_node_urls: list[str],
    beacon_node_urls_proposal: list[str],
    builder_urls: list[str],
    enable_keymanager_api: bool,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> CLIArgs:
    # CLI args can be overridden through indirect parametrization
    indirect_params = getattr(request, "param", {})
    beacon_node_urls = indirect_params.get("beacon_node_urls", beacon_node_urls)
    attestation_consensus_threshold = indirect_params.get(
        "attestation_consensus_threshold", None
    )
    use_external_builder = indirect_params.get("use_external_builder", False)
    ignore_spec_mismatch = indirect_params.get("ignore_spec_mismatch", False)
    force_json_wire_format = indirect_params.get("force_json_wire_format", False)

    return CLIArgs(
        network=Network._TESTS,
        network_custom_config_path=None,
        remote_signer_url=None if enable_keymanager_api else remote_signer_url,
        beacon_node_urls=beacon_node_urls,
        beacon_node_urls_proposal=beacon_node_urls_proposal,
        attestation_consensus_threshold=_process_attestation_consensus_threshold(
            attestation_consensus_threshold, beacon_node_urls
        ),
        fee_recipient="0xfee0000000000000000000000000000000000000",
        data_dir=str(tmp_path),
        graffiti=encode_graffiti("graffiti-in-pytest"),
        gas_limit=30_000_000,
        use_external_builder=use_external_builder,
        builder_urls=builder_urls,
        builder_boost_factor=90,
        builder_min_bid=0,
        builder_max_execution_payment=123,
        enable_doppelganger_detection=False,
        enable_keymanager_api=enable_keymanager_api,
        keymanager_api_token_file_path=tmp_path / "keymanager-api-token.txt",
        keymanager_api_address="localhost",
        keymanager_api_port=8001,
        metrics_address="localhost",
        metrics_port=8000,
        log_level=logging.INFO,
        ignore_spec_mismatch=ignore_spec_mismatch,
        force_json_wire_format=force_json_wire_format,
        disable_slashing_detection=False,
    )


@pytest.fixture(autouse=True, scope="session")
def _init_observability() -> None:
    init_observability(
        log_level=logging.DEBUG,
        data_dir=Path("/tmp"),
    )


@pytest.fixture
def fork(request: pytest.FixtureRequest) -> Generator[Fork, None, None]:
    requested_fork = getattr(request, "param", Fork.GLOAS)

    with (
        mock.patch.object(BeaconChain, "current_fork", requested_fork),
        mock.patch.object(
            BeaconNode,
            "_fork_for_slot",
            return_value=requested_fork,
        ),
    ):
        yield requested_fork


@pytest.fixture(scope="session")
def validators() -> list[ValidatorIndexPubkey]:
    return [
        ValidatorIndexPubkey(
            index=0,
            pubkey="0x96bfa404bc76604bd7dfa6e3ea278fd485c9ed2bfdc327fc4c4b30558d5d9f52b5bdfe655f6d7268575e36f83aae12bf",
            status=SchemaBeaconAPI.ValidatorStatus.ACTIVE_ONGOING,
        ),
        ValidatorIndexPubkey(
            index=1,
            pubkey="0x9268da601a7bd2bfd2360b2a7d5454c81162f4c45e9064bbc924053fbabb469a5575a2c94706789aa67f3a537486a584",
            status=SchemaBeaconAPI.ValidatorStatus.ACTIVE_ONGOING,
        ),
        ValidatorIndexPubkey(
            index=2,
            pubkey="0xb8e2957d19485687399c6f494362c7dba493af0a14f9a12f42e4162cb8863680b215140f664f391df9bba9a94e7d21f6",
            status=SchemaBeaconAPI.ValidatorStatus.ACTIVE_ONGOING,
        ),
        ValidatorIndexPubkey(
            index=3,
            pubkey="0xa726a29d893ed05045fdb1b6f67e9b9ed3e2aca6799b5398877b89f499aa2348d6d7958af5578e86102dc2faad1da6af",
            status=SchemaBeaconAPI.ValidatorStatus.PENDING_QUEUED,
        ),
        ValidatorIndexPubkey(
            index=4,
            pubkey="0xb30b39cb658f0ee7de717cd29d99dec29d9cc335d7ffc7cc9c6ceff24d2eab60a12ad0ce6cabf6ee981184f869cede1f",
            status=SchemaBeaconAPI.ValidatorStatus.ACTIVE_EXITING,
        ),
    ]


@pytest.fixture(scope="session")
def random_active_validator(
    validators: list[ValidatorIndexPubkey],
) -> ValidatorIndexPubkey:
    return random.choice([v for v in validators if v.status in ACTIVE_STATUSES])


@pytest.fixture
def empty_db(tmp_path: Path) -> Generator[DB, None]:
    with DB(data_dir=str(tmp_path)) as db:
        db.run_migrations()
        yield db


@pytest.fixture(scope="session")
def process_pool_executor() -> ProcessPoolExecutor:
    return ProcessPoolExecutor()


@pytest.fixture
async def keymanager(
    empty_db: DB,
    multi_beacon_node_with_mocked_endpoints: MultiBeaconNode,
    remote_signer_url: str,
    vero: Vero,
    process_pool_executor: ProcessPoolExecutor,
    validators: list[ValidatorIndexPubkey],
    _mocked_remote_signer_endpoints: None,
) -> AsyncGenerator[Keymanager, None]:
    async with Keymanager(
        db=empty_db,
        multi_beacon_node=multi_beacon_node_with_mocked_endpoints,
        vero=vero,
        process_pool_executor=process_pool_executor,
    ) as keymanager:
        yield keymanager


@pytest.fixture
def duty_cache(cli_args: CLIArgs) -> DutyCache:
    return DutyCache(data_dir=cli_args.data_dir)


@pytest.fixture
async def signature_provider(
    enable_keymanager_api: bool,
    cli_args: CLIArgs,
    keymanager: Keymanager,
    vero: Vero,
    remote_signer_url: str,
    process_pool_executor: ProcessPoolExecutor,
    validators: list[ValidatorIndexPubkey],
) -> AsyncGenerator[SignatureProvider, None]:
    if enable_keymanager_api:
        # import the default fixture validators into the Keymanager provider
        await keymanager.import_remote_keys(
            remote_keys=[
                SchemaKeymanagerAPI.RemoteKey(pubkey=v.pubkey, url=remote_signer_url)
                for v in validators
            ],
        )
        yield keymanager
    else:
        if cli_args.remote_signer_url is None:
            raise RuntimeError(
                "remote_signer_url is None despite disabled Keymanager API"
            )
        async with RemoteSigner(
            url=cli_args.remote_signer_url,
            vero=vero,
            timeouts=cli_args.timeouts,
            process_pool_executor=process_pool_executor,
        ) as remote_signer:
            yield remote_signer


@pytest.fixture
async def validator_status_tracker(
    multi_beacon_node: MultiBeaconNode,
    signature_provider: SignatureProvider,
    vero: Vero,
) -> ValidatorStatusTrackerService:
    validator_status_tracker = ValidatorStatusTrackerService(
        multi_beacon_node=multi_beacon_node,
        signature_provider=signature_provider,
        vero=vero,
    )
    await validator_status_tracker.initialize()
    return validator_status_tracker


@pytest.fixture
def vero(cli_args: CLIArgs, _unregister_prometheus_metrics: None) -> Vero:
    return Vero(cli_args=cli_args)


@pytest.fixture
async def multi_beacon_node(
    vero: Vero,
    request: pytest.FixtureRequest,
) -> AsyncGenerator[MultiBeaconNode, None]:
    # Skip initializing beacon nodes by default in tests
    # (initialization requires mocking API endpoints which can be impractical)
    async with MultiBeaconNode(vero=vero, skip_init=True) as mbn:
        yield mbn


@pytest.fixture
async def multi_beacon_node_with_mocked_endpoints(
    _mocked_beacon_node_endpoints: None,
    multi_beacon_node: MultiBeaconNode,
) -> MultiBeaconNode:
    return multi_beacon_node


@pytest.fixture
def beacon_chain(vero: Vero) -> BeaconChain:
    # Just a convenience fixture
    return vero.beacon_chain


@pytest.fixture(autouse=True)
async def _virtual_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Advance virtual time to the next scheduled timer when the event loop is idle."""
    loop = asyncio.get_running_loop()
    selector = getattr(loop, "_selector", None)
    if not isinstance(selector, BaseSelector):
        pytest.fail(
            f"Virtual clock requires a BaseSelector on {type(loop).__name__}._selector"
        )

    # Allow real I/O (e.g. mock HTTP responses) to complete before advancing time.
    io_grace_period = 0.005
    select = selector.select
    wall_time = time.time
    monotonic = time.monotonic
    offset = 0.0

    def select_with_skip(timeout: float | None = None) -> list[tuple[SelectorKey, int]]:
        nonlocal offset
        if timeout is None or timeout <= io_grace_period:
            return select(timeout)
        start = monotonic()
        events = select(io_grace_period)
        if not events:
            offset += max(0.0, timeout - (monotonic() - start))
        return events

    class VirtualDateTime(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> "VirtualDateTime":
            return cls.fromtimestamp(time.time(), tz)

    monkeypatch.setattr(selector, "select", select_with_skip)
    monkeypatch.setattr(time, "monotonic", lambda: monotonic() + offset)
    monkeypatch.setattr(time, "time", lambda: wall_time() + offset)
    # APScheduler checks both job deadlines and missed runs against datetime.now().
    monkeypatch.setattr("apscheduler.schedulers.base.datetime", VirtualDateTime)
    monkeypatch.setattr("apscheduler.executors.base.datetime", VirtualDateTime)


@pytest.fixture
def spec(vero: Vero) -> SpecGloas:
    # Just a convenience fixture
    return vero.spec


@pytest.fixture
def _unregister_prometheus_metrics() -> Generator[None, None, None]:
    """
    Clears the prometheus registry metrics after a test is done running.
    """
    yield
    collectors = tuple(prometheus_client.REGISTRY._collector_to_names.keys())
    for collector in collectors:
        prometheus_client.REGISTRY.unregister(collector)
