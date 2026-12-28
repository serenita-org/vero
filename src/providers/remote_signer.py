"""Provides methods for interacting with a remote signer through the [Remote Signing API](https://github.com/ethereum/remote-signing-api)."""

import asyncio
import contextlib
import functools
import logging
from concurrent.futures import ProcessPoolExecutor
from types import TracebackType
from typing import Any, Self

import aiohttp
import msgspec.json
from aiohttp import ClientTimeout
from aiohttp.hdrs import ACCEPT, CONTENT_TYPE, USER_AGENT
from yarl import URL

from args import Timeouts
from observability import get_service_name, get_service_version
from observability.api_client import RequestLatency, ServiceType
from providers._headers import ContentType
from providers._response import raise_for_response_size
from schemas import SchemaRemoteSigner

from .signature_provider import SignatureProvider
from .vero import Vero

_MAX_RESPONSE_BYTES = 64 * 2**20  # 64 MiB
_MAX_ERROR_RESPONSE_BYTES = 1 * 2**20  # 1 MiB
_SIGN_ENDPOINT_PATH = "/api/v1/eth2/sign/{identifier}"
_SIGN_ACCEPT_HEADERS = {ACCEPT: ContentType.TEXT_PLAIN.value}


class HealthcheckEndpointNotSupported(Exception):
    pass


def _sign_messages_in_separate_process(
    remote_signer_url: str,
    timeouts: Timeouts,
    messages: list[SchemaRemoteSigner.SignableMessageT],
    identifiers: list[str],
    batch_size: int,
) -> list[str]:
    async def _sign_messages() -> list[str]:
        signatures: list[str] = []
        async with RemoteSigner(
            url=remote_signer_url,
            vero=None,
            process_pool_executor=None,
            timeouts=timeouts,
        ) as signer:
            for i in range(0, len(messages), batch_size):
                messages_batch = messages[i : i + batch_size]
                identifiers_batch = identifiers[i : i + batch_size]
                tasks = [
                    signer.sign(msg, identifier)
                    for msg, identifier in zip(
                        messages_batch,
                        identifiers_batch,
                        strict=True,
                    )
                ]
                batch = await asyncio.gather(*tasks)
                signatures.extend(signature for _, signature, _ in batch)
        return signatures

    return asyncio.run(_sign_messages())


class RemoteSigner(SignatureProvider):
    MAX_SCORE = 100
    SCORE_DELTA_SUCCESS = 1
    SCORE_DELTA_FAILURE = 20
    HIGH_PRIORITY_MESSAGE_TYPES = (
        SchemaRemoteSigner.BeaconBlockV2SignableMessage,
        SchemaRemoteSigner.RandaoRevealSignableMessage,
        SchemaRemoteSigner.AttestationSignableMessage,
        SchemaRemoteSigner.SyncCommitteeMessageSignableMessage,
    )

    def __init__(
        self,
        url: str,
        vero: Vero | None,
        process_pool_executor: ProcessPoolExecutor | None,
        *,
        timeouts: Timeouts | None = None,
    ):
        self.logger = logging.getLogger(self.__class__.__name__)

        self._timeouts = (
            vero.cli_args.timeouts if vero is not None else timeouts or Timeouts()
        )
        self.url = url
        # netloc without the user+password part to avoid
        # exposing credentials in telemetry / unexpectedly
        _netloc = URL(self.url).host_port_subcomponent
        if not _netloc:
            raise ValueError(f"Failed to parse netloc from {self.url}")
        self.netloc = _netloc

        self._score = RemoteSigner.MAX_SCORE
        self._run_health_poll = vero is not None
        self._health_poll_task: asyncio.Task[None] | None = None
        self._task_manager = vero.task_manager if vero is not None else None
        self._is_closed = False
        self.metrics = vero.metrics if vero else None

        self.process_pool_executor = process_pool_executor

        self.low_priority_client_session: aiohttp.ClientSession | None = None
        self.high_priority_client_session: aiohttp.ClientSession | None = None
        self._json_encoder = msgspec.json.Encoder()

    async def __aenter__(self) -> Self:
        headers = {
            ACCEPT: ContentType.JSON.value,
            CONTENT_TYPE: ContentType.JSON.value,
            USER_AGENT: f"{get_service_name()}/{get_service_version()}",
        }

        # web3signer defaults to 20 vertx workers for handling signing requests
        # Using 2 aiohttp ClientSessions here - one for lower priority
        # signing requests like selection proofs, aggregations.
        # That session may use up to 10 connections at once.
        # Then there's the high priority session for things like
        # signing blocks and attestations, where
        # every ms counts.
        self.low_priority_client_session = aiohttp.ClientSession(
            base_url=self.url,
            connector=aiohttp.TCPConnector(limit=10),
            headers=headers,
            trace_configs=[
                RequestLatency(
                    netloc=self.netloc,
                    service_type=ServiceType.REMOTE_SIGNER,
                ),
            ],
            timeout=ClientTimeout(
                total=self._timeouts.remote_signer_low_priority_ms / 1_000
            ),
        )

        self.high_priority_client_session = aiohttp.ClientSession(
            base_url=self.url,
            headers=headers,
            trace_configs=[
                RequestLatency(
                    netloc=self.netloc,
                    service_type=ServiceType.REMOTE_SIGNER,
                ),
            ],
            timeout=ClientTimeout(
                total=self._timeouts.remote_signer_high_priority_ms / 1_000
            ),
        )

        if self._run_health_poll:
            self._health_poll_task = asyncio.create_task(
                self.poll_health_periodically(),
                name=f"remote-signer-poll-health-{self.url}",
            )
            if self._task_manager is not None:
                self._task_manager.add_existing_task(self._health_poll_task)
        self._is_closed = False

        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._is_closed:
            return
        self._is_closed = True

        if self._health_poll_task is not None:
            self._health_poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._health_poll_task

        for session in (
            self.low_priority_client_session,
            self.high_priority_client_session,
        ):
            if session is not None and not session.closed:
                await session.close()

    @property
    def score(self) -> int:
        return self._score

    @score.setter
    def score(self, value: int) -> None:
        self._score = max(0, min(value, RemoteSigner.MAX_SCORE))
        if self.metrics:
            self.metrics.remote_signer_score_g.labels(netloc=self.netloc).set(
                self._score
            )

    async def get_public_keys(self) -> list[str]:
        _endpoint = "/api/v1/eth2/publicKeys"
        session = self.low_priority_client_session
        if session is None:
            raise RuntimeError("RemoteSigner low_priority_client_session is not set")

        async with session.get(_endpoint) as resp:
            if not resp.ok:
                raise ValueError(
                    "NOK status code received "
                    f"({resp.status}) from remote signer: "
                    f"{await self._read_error_text(resp)}",
                )

            pubkeys: list[str] = await self._read_json(resp)
            return pubkeys

    @staticmethod
    async def _read_error_text(response: aiohttp.ClientResponse) -> str:
        raise_for_response_size(response, _MAX_ERROR_RESPONSE_BYTES)
        return await response.text()

    @staticmethod
    async def _read_json(response: aiohttp.ClientResponse) -> Any:
        raise_for_response_size(response, _MAX_RESPONSE_BYTES)
        return await response.json()

    @staticmethod
    async def _read_bytes(response: aiohttp.ClientResponse) -> bytes:
        raise_for_response_size(response, _MAX_RESPONSE_BYTES)
        return await response.read()

    async def sign(
        self,
        message: SchemaRemoteSigner.SignableMessageT,
        identifier: str,
    ) -> tuple[SchemaRemoteSigner.SignableMessageT, str, str]:
        """:param message: SignableMessage to sign
        :param identifier: BLS public key in hex format for which data to sign
        :
        """
        session = (
            self.high_priority_client_session
            if isinstance(message, RemoteSigner.HIGH_PRIORITY_MESSAGE_TYPES)
            else self.low_priority_client_session
        )
        if session is None:
            raise RuntimeError("RemoteSigner client session is not set")

        request_type = message.__class__.__name__
        async with session.post(
            _SIGN_ENDPOINT_PATH.format(identifier=identifier),
            headers=_SIGN_ACCEPT_HEADERS,
            data=self._json_encoder.encode(message),
            trace_request_ctx=dict(
                path=_SIGN_ENDPOINT_PATH,
                request_type=request_type,
            ),
        ) as resp:
            if not resp.ok:
                raise ValueError(
                    "NOK status code received "
                    f"({resp.status}) for {request_type} from remote signer: "
                    f"{await self._read_error_text(resp)}",
                )

            if self.metrics:
                self.metrics.signed_messages_c.labels(
                    signable_message_type=request_type,
                ).inc()
            return (
                message,
                (await self._read_bytes(resp)).decode(),
                identifier,
            )

    async def sign_in_batches(
        self,
        messages: list[SchemaRemoteSigner.SignableMessageT],
        identifiers: list[str],
        batch_size: int = 100,
    ) -> list[tuple[SchemaRemoteSigner.SignableMessageT, str, str]]:
        """Signs messages in batches and returns a list of tuples containing the message,
        its signature, and the corresponding identifier.

        :param messages: List of SignableMessage objects to sign.
        :param identifiers: List of corresponding identifiers that should be used to
                            sign the messages.
        :param batch_size: Size of the batch of messages to sign in each iteration.
        :return: List of tuples (SignableMessage, signature, identifier).

        Large amounts of messages (more than `batch_size`) are signed in a separate
        process to avoid blocking the event loop.
        """
        if self.process_pool_executor is None:
            raise RuntimeError("self.process_pool_executor is None")

        if len(messages) != len(identifiers):
            raise ValueError(
                "Number of messages does not match the number of identifiers",
            )

        if len(messages) <= batch_size:
            return await asyncio.gather(
                *(
                    self.sign(message, identifier)
                    for message, identifier in zip(messages, identifiers, strict=True)
                ),
            )

        # For large amounts of messages, run the signing process in a separate
        # process to avoid blocking the event loop for too long
        loop = asyncio.get_running_loop()
        self.logger.debug(f"Signing {len(messages)} messages in a separate process")
        signatures = await loop.run_in_executor(
            self.process_pool_executor,
            functools.partial(
                _sign_messages_in_separate_process,
                remote_signer_url=self.url,
                timeouts=self._timeouts,
                messages=messages,
                identifiers=identifiers,
                batch_size=batch_size,
            ),
        )
        return list(zip(messages, signatures, identifiers, strict=True))

    async def get_healthcheck_status(self) -> None:
        _endpoint = "/healthcheck"
        session = self.low_priority_client_session
        if session is None:
            raise RuntimeError("RemoteSigner low_priority_client_session is not set")

        async with session.get(
            _endpoint,
            timeout=ClientTimeout(
                total=self._timeouts.remote_signer_healthcheck_ms / 1_000
            ),
            trace_request_ctx=dict(
                path=_endpoint,
            ),
        ) as resp:
            if resp.status == 404:
                # Healthcheck endpoint not supported
                self.logger.warning(
                    f"Healthcheck endpoint returned 404 status code - disabling healthcheck polling for {self.netloc}"
                )
                raise HealthcheckEndpointNotSupported

            resp.raise_for_status()

            decoded_response = msgspec.json.decode(
                await self._read_bytes(resp),
                type=SchemaRemoteSigner.HealthCheckResponse,
            )
            if decoded_response.status == "UP" and decoded_response.outcome == "UP":
                self.score += RemoteSigner.SCORE_DELTA_SUCCESS
            else:
                self.logger.warning(
                    f"Remote signer ({self.netloc}) unhealthy: {decoded_response}"
                )
                self.score -= RemoteSigner.SCORE_DELTA_FAILURE

    async def poll_health_periodically(self) -> None:
        interval = 1.0

        loop = asyncio.get_running_loop()
        next_run = loop.time()

        while True:
            try:
                await self.get_healthcheck_status()
            except HealthcheckEndpointNotSupported:
                break
            except Exception as e:
                self.score -= RemoteSigner.SCORE_DELTA_FAILURE
                self.logger.exception(f"Failed to get healthcheck response: {e!r}")

            next_run += interval
            await asyncio.sleep(max(0.0, next_run - loop.time()))
