import asyncio
import ipaddress
import logging
from typing import TYPE_CHECKING

from yarl import URL

from args import split_builder_url
from schemas import SchemaBeaconAPI, SchemaRemoteSigner, SchemaShared

if TYPE_CHECKING:
    from collections.abc import Iterator

    from providers import SignatureProvider

    from .vero import Vero


def get_default_auth_data(url: URL) -> bytes:
    host = url.host
    if host is None:
        raise ValueError(f"No host in URL: {url}")

    if ":" in host:  # IPv6 literal
        address = ipaddress.IPv6Address(host)
        mapped = address.ipv4_mapped
        if mapped is not None:
            # Auth data requires hex groups; newer Python versions use mixed notation.
            value = int(mapped)
            host = f"::ffff:{value >> 16:x}:{value & 0xFFFF:x}"
        else:
            host = address.compressed
        host = f"[{host}]"

    return host.encode("ascii")


class Builder:
    def __init__(self, builder_url: str):
        base_url, self._auth_data_override = split_builder_url(builder_url)
        self.base_url = URL(base_url)
        self.logger = logging.getLogger(self.__class__.__name__)

        self._bid_request_auth_cache: dict[
            tuple[int, str], SchemaShared.SignedBuilderRequestAuth
        ] = {}

    async def cache_bid_request_auth_data(
        self,
        proposer_duty: SchemaBeaconAPI.ProposerDuty,
        signature_provider: "SignatureProvider",
        uppercase_fork: SchemaShared.UpperCaseForkString,
    ) -> None:
        _cache_key = (int(proposer_duty.slot), proposer_duty.pubkey)
        if _cache_key in self._bid_request_auth_cache:
            return

        self.logger.debug(f"Caching bid request auth data for {_cache_key}")

        # TODO [Gloas] support variable data from Keymgr API
        auth_data = self._auth_data_override or (
            "0x" + get_default_auth_data(url=self.base_url).hex()
        )
        message, signature, _ = await signature_provider.sign(
            message=SchemaRemoteSigner.BuilderRequestAuthSignableMessage(
                builder_request_auth=SchemaRemoteSigner.VersionedBuilderRequestAuth(
                    version=uppercase_fork,
                    data=SchemaShared.BuilderRequestAuth(
                        data=auth_data,
                        slot=proposer_duty.slot,
                    ),
                ),
            ),
            identifier=proposer_duty.pubkey,
        )

        self._bid_request_auth_cache[_cache_key] = (
            SchemaShared.SignedBuilderRequestAuth(
                message=message.builder_request_auth.data,
                signature=signature,
            )
        )

    def prune(self, *, finished_proposal_slot: int) -> None:
        for cache_key in list(self._bid_request_auth_cache):
            proposal_slot, _ = cache_key
            if proposal_slot <= finished_proposal_slot:
                del self._bid_request_auth_cache[cache_key]

    def get_signed_builder_request_auth(
        self,
        slot: int,
        proposer_pubkey: str,
    ) -> SchemaShared.SignedBuilderRequestAuth:
        _cache_key = (slot, proposer_pubkey)
        try:
            return self._bid_request_auth_cache[_cache_key]
        except KeyError:
            raise KeyError(
                f"No builder request auth for {_cache_key} -> {self.base_url}"
            ) from None


class MultiBuilder:
    def __init__(self, vero: "Vero"):
        self.builders = [Builder(url) for url in vero.cli_args.builder_urls]

    async def cache_bid_request_auth_data(
        self,
        *,
        proposer_duty: SchemaBeaconAPI.ProposerDuty,
        signature_provider: "SignatureProvider",
        uppercase_fork: SchemaShared.UpperCaseForkString,
    ) -> None:
        await asyncio.gather(
            *(
                b.cache_bid_request_auth_data(
                    proposer_duty=proposer_duty,
                    signature_provider=signature_provider,
                    uppercase_fork=uppercase_fork,
                )
                for b in self.builders
            )
        )

    def _builders_with_auth(
        self, *, slot: int, proposer_pubkey: str
    ) -> "Iterator[tuple[Builder, SchemaShared.SignedBuilderRequestAuth]]":
        for builder in self.builders:
            try:
                auth = builder.get_signed_builder_request_auth(
                    slot=slot, proposer_pubkey=proposer_pubkey
                )
            except KeyError as e:
                builder.logger.warning(f"{e!r}")
                continue
            yield builder, auth

    def get_builder_preferences_entries(
        self, *, slot: int, proposer_pubkey: str, max_exec_payment: str
    ) -> list[SchemaBeaconAPI.BuilderPreferencesEntry]:
        return [
            SchemaBeaconAPI.BuilderPreferencesEntry(
                proposer_pubkey=proposer_pubkey,
                url=str(builder.base_url),
                auth=auth,
                max_execution_payment=max_exec_payment,
            )
            for builder, auth in self._builders_with_auth(
                slot=slot, proposer_pubkey=proposer_pubkey
            )
        ]

    def get_builder_entries(
        self,
        *,
        slot: int,
        proposer_pubkey: str,
        max_exec_payment: str,
        min_bid: str,
        builder_boost_factor: str,
    ) -> list[SchemaBeaconAPI.BuilderEntry]:
        return [
            SchemaBeaconAPI.BuilderEntry(
                url=str(builder.base_url),
                auth=auth,
                builder_pubkeys=[],
                max_execution_payment=max_exec_payment,
                min_bid=min_bid,
                builder_boost_factor=builder_boost_factor,
            )
            for builder, auth in self._builders_with_auth(
                slot=slot, proposer_pubkey=proposer_pubkey
            )
        ]

    def prune(self, *, finished_proposal_slot: int) -> None:
        for builder in self.builders:
            builder.prune(finished_proposal_slot=finished_proposal_slot)
