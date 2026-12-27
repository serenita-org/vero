import asyncio
import contextlib
import datetime as dt
from types import TracebackType
from typing import TYPE_CHECKING, Self, Unpack

import msgspec
from apscheduler.jobstores.base import JobLookupError

from duty_types import index_duties_by_slot
from observability import ErrorType
from providers import BeaconNode
from schemas import SchemaBeaconAPI, SchemaRemoteSigner
from services.validator_duty_service import (
    ValidatorDutyService,
    ValidatorDutyServiceOptions,
)
from spec import PayloadAttestationData, preset_types
from spec.slot_components import get_slot_component_duration_ms

if TYPE_CHECKING:
    from duty_types import PtcDuties


_PRODUCE_JOB_ID = "PtcService.attest_if_not_yet_attested-slot-{duty_slot}"


class PtcService(ValidatorDutyService):
    def __init__(self, **kwargs: Unpack[ValidatorDutyServiceOptions]) -> None:
        super().__init__(**kwargs)

        self._payload_attestation_due_s = (
            get_slot_component_duration_ms(
                basis_points=self.spec.PAYLOAD_ATTESTATION_DUE_BPS,
                slot_duration_ms=self.spec.SLOT_DURATION_MS,
            )
            / 1_000
        )

        self.ptc_duties: PtcDuties = {}
        self.ptc_duties_dependent_roots: dict[int, str] = dict()

    async def __aenter__(self) -> Self:
        self.task_manager.create_task(self.update_duties())
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def has_duty_for_slot(self, slot: int) -> bool:
        epoch = slot // self.beacon_chain.SLOTS_PER_EPOCH
        return slot in self.ptc_duties.get(epoch, {})

    async def wait_for_duty_completion(self) -> None:
        # Not waiting for PTC duty completion during shutdown
        # since it:
        # - is not critical
        # - is not incentivized
        # - for those reasons shouldn't delay the shutdown process
        return

    async def on_new_slot(self, slot: int, is_new_epoch: bool) -> None:
        # Schedule attestation job at the attestation deadline in case
        # it is not triggered earlier by a new ExecutionPayloadAvailableEvent,
        # aiming to attest self._payload_attestation_due_s into the slot at the latest.
        _produce_deadline = dt.datetime.fromtimestamp(
            timestamp=self.beacon_chain.get_timestamp_for_slot(slot)
            + self._payload_attestation_due_s,
            tz=dt.UTC,
        )

        self.scheduler.add_job(
            func=self.attest_if_not_yet_attested,
            trigger="date",
            next_run_time=_produce_deadline,
            kwargs=dict(slot=slot),
            id=_PRODUCE_JOB_ID.format(duty_slot=slot),
            replace_existing=True,
        )

        # At the start of an epoch, update duties
        if is_new_epoch:
            self.task_manager.create_task(super().update_duties())

    async def handle_execution_payload_available_event(
        self,
        event: SchemaBeaconAPI.ExecutionPayloadAvailableEvent,
        beacon_node: BeaconNode,
    ) -> None:
        # Ignore the event if we've already started attesting
        if int(event.slot) <= self._last_slot_duty_started_for:
            self.logger.warning(f"Ignoring late EPA event for slot {event.slot}")
            return

        await self.attest_if_not_yet_attested(
            slot=int(event.slot),
            payload_available_event=event,
            event_beacon_node=beacon_node,
        )

    async def handle_head_event(
        self, event: SchemaBeaconAPI.HeadV2Event, _: str
    ) -> None:
        event_slot = int(event.data.slot)
        epoch = event_slot // self.beacon_chain.SLOTS_PER_EPOCH
        gloas_fork_epoch = self.beacon_chain.GLOAS_FORK_EPOCH

        if epoch < gloas_fork_epoch:
            return

        next_epoch_dependent_root = event.data.next_epoch_dependent_root
        # Activation-epoch PTC duties depend on balances updated at the end of
        # the previous epoch, so their dependent root is one epoch more recent.
        current_ptc_dependent_root = (
            next_epoch_dependent_root
            if epoch == gloas_fork_epoch
            else event.data.current_epoch_dependent_root
        )
        if current_ptc_dependent_root != self.ptc_duties_dependent_roots.get(
            epoch
        ) or next_epoch_dependent_root != self.ptc_duties_dependent_roots.get(
            epoch + 1
        ):
            self.logger.info(
                "Head event duty dependent root mismatch -> updating duties",
            )
            self.task_manager.create_task(super().update_duties())

    def _get_duties_for_slot(self, slot: int) -> set[SchemaBeaconAPI.PtcDuty]:
        epoch = slot // self.beacon_chain.SLOTS_PER_EPOCH
        return self.ptc_duties.get(epoch, {}).pop(slot, set())

    async def _attest(
        self,
        slot: int,
        duties: set[SchemaBeaconAPI.PtcDuty],
        payload_att_data: PayloadAttestationData | None,
    ) -> None:
        self.logger.debug(f"Attesting for {slot=}, {len(duties)} duties")
        if payload_att_data is None:
            payload_att_data = (
                await self.multi_beacon_node.produce_payload_attestation_data(
                    slot=slot,
                )
            )
            if payload_att_data is None:
                return

        # Sign and publish as signed messages become available.
        message = SchemaRemoteSigner.PayloadAttestationSignableMessage(
            fork_info=self.beacon_chain.get_fork_info(slot=slot),
            payload_attestation_message=SchemaRemoteSigner.PayloadAttestationMessage(
                version=payload_att_data.fork.to_uppercase(),
                data=msgspec.Raw(payload_att_data.to_json()),
            ),
        )
        signing_coros = [
            self.signature_provider.sign(
                message=message,
                identifier=duty.pubkey,
            )
            for duty in duties
        ]

        signed_messages = []
        pubkey_to_duty = {d.pubkey: d for d in duties}
        payload_attestation_message_type = preset_types(
            self.beacon_chain.current_fork
        ).payload_attestation_message
        for result in await asyncio.gather(*signing_coros, return_exceptions=True):
            if isinstance(result, BaseException):
                self.metrics.errors_c.labels(error_type=ErrorType.SIGNATURE.value).inc()
                self.logger.error(
                    f"Failed to get signature for PTC message for slot {slot}: {result!r}",
                    exc_info=result,
                )
                continue

            _msg, sig, pubkey = result
            duty = pubkey_to_duty[pubkey]
            signed_messages.append(
                payload_attestation_message_type.from_json(
                    msgspec.json.encode(
                        {
                            "validator_index": duty.validator_index,
                            "data": msgspec.Raw(payload_att_data.to_json()),
                            "signature": sig,
                        }
                    )
                ),
            )

        await self.multi_beacon_node.publish_payload_attestation_messages(
            messages=signed_messages,
            fork=self.beacon_chain.current_fork,
        )
        self.logger.info(
            f"Published PTC attestations for slot {slot}, count: {len(signed_messages)}",
        )
        # TODO [Gloas] update Grafana dashboard - show PTC attestations
        self.metrics.vc_published_ptc_attestations_c.inc(
            amount=len(signed_messages),
        )

    async def attest_if_not_yet_attested(
        self,
        slot: int,
        payload_available_event: SchemaBeaconAPI.ExecutionPayloadAvailableEvent
        | None = None,
        event_beacon_node: BeaconNode | None = None,
    ) -> None:
        """Attest early for a fully available block, otherwise use the deadline."""
        if slot <= self._last_slot_duty_started_for:
            raise RuntimeError(
                f"Not attesting to slot {slot} - already started PTC attesting to slot {self._last_slot_duty_started_for}"
            )

        if slot != self.beacon_chain.current_slot:
            raise RuntimeError(
                f"Invalid slot for PTC attestation: {slot}. Current slot: {self.beacon_chain.current_slot}"
            )

        payload_att_data = None
        if payload_available_event is not None:
            if event_beacon_node is None:
                raise RuntimeError(
                    "event_beacon_node must be provided with payload_available_event"
                )

            if not self.has_duty_for_slot(slot):
                return

            payload_att_data = (
                await self.multi_beacon_node.produce_payload_attestation_data(
                    slot=slot,
                    beacon_node=event_beacon_node,
                )
            )
            # The deadline or another event may have claimed the duties while we waited.
            if (
                slot <= self._last_slot_duty_started_for
                or slot != self.beacon_chain.current_slot
            ):
                self.logger.debug(
                    f"Duties for {slot=} claimed while waiting for event node data"
                )
                return
            if payload_att_data is None:
                self.logger.warning(
                    f"EPA event-emitting beacon node ({event_beacon_node.netloc}) "
                    f"returned no payload attestation data for {slot=}; "
                    f"deferring to deadline"
                )
                return

            event_root = bytes.fromhex(
                payload_available_event.block_root.removeprefix("0x")
            )
            if payload_att_data.beacon_block_root != event_root:
                self.logger.warning(
                    f"EPA event-emitting beacon node ({event_beacon_node.netloc}) "
                    f"attestation data for a different block root "
                    f"than the EPA event for {slot=}; "
                    f"node=0x{payload_att_data.beacon_block_root.hex()} "
                    f"event={payload_available_event.block_root}"
                )
                return

            if not payload_att_data.payload_present:
                self.logger.warning(
                    f"EPA event-emitting beacon node ({event_beacon_node.netloc}) "
                    f"reports no payload for {slot=}; deferring to deadline"
                )
                return

            if not payload_att_data.blob_data_available:
                self.logger.warning(
                    f"EPA event-emitting beacon node ({event_beacon_node.netloc}) "
                    f"reports no blob data for {slot=}; deferring to deadline"
                )
                return

            with contextlib.suppress(JobLookupError):
                self.scheduler.remove_job(
                    job_id=_PRODUCE_JOB_ID.format(duty_slot=slot),
                )

        duties = self._get_duties_for_slot(slot)
        if duties:
            self._last_slot_duty_started_for = slot
            try:
                await self._attest(
                    slot=slot,
                    duties=duties,
                    payload_att_data=payload_att_data,
                )
            finally:
                self._last_slot_duty_completed_for = slot

    def _prune_duties(self) -> None:
        current_epoch = self.beacon_chain.current_epoch
        for epoch in list(self.ptc_duties.keys()):
            if epoch < current_epoch:
                del self.ptc_duties[epoch]

        for epoch in list(self.ptc_duties_dependent_roots.keys()):
            if epoch < current_epoch:
                del self.ptc_duties_dependent_roots[epoch]

    async def _update_duties(self) -> None:
        current_epoch = self.beacon_chain.current_epoch
        if current_epoch < self.beacon_chain.GLOAS_FORK_EPOCH:
            return

        _validator_indices = (
            self.validator_status_tracker_service.active_or_pending_indices
        )
        if len(_validator_indices) == 0:
            self.logger.warning(
                "Not updating duties - no active or pending validators",
            )
            return

        for epoch in (current_epoch, current_epoch + 1):
            self.logger.debug(f"Updating PTC duties for epoch {epoch}")

            response = await self.multi_beacon_node.get_ptc_duties(
                epoch=epoch,
                indices=_validator_indices,
            )
            self.logger.debug(
                f"Dependent root for PTC duties for epoch {epoch} - {response.dependent_root}",
            )

            if response.dependent_root == self.ptc_duties_dependent_roots.get(
                epoch,
                None,
            ):
                # We already processed these same duties
                self.logger.debug(
                    f"Skipping further processing of retrieved PTC duties for epoch {epoch} - we already have duties with dependent root {self.ptc_duties_dependent_roots.get(epoch)}",
                )
                continue

            self.ptc_duties[epoch] = index_duties_by_slot(response.data)

            self.logger.debug(
                f"Updated duties for epoch {epoch} -> {sum(map(len, self.ptc_duties[epoch].values()))} duties",
            )

            # Only set the dependent root value once all duties for the epoch have been
            # successfully added. That way if something fails, another attempt will be
            # made later thanks to the retry mechanism in `ValidatorDutyService.update_duties`
            self.ptc_duties_dependent_roots[epoch] = response.dependent_root

        self._prune_duties()
