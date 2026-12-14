from collections import defaultdict
from collections.abc import Iterable

from schemas import SchemaBeaconAPI
from spec.common import Epoch, Slot

AttesterDuties = dict[
    Epoch, dict[Slot, set[SchemaBeaconAPI.AttesterDutyWithSelectionProof]]
]
ProposerDuties = dict[Epoch, dict[Slot, set[SchemaBeaconAPI.ProposerDuty]]]
PtcDuties = dict[Epoch, dict[Slot, set[SchemaBeaconAPI.PtcDuty]]]
SyncPeriod = int
SyncDuties = dict[SyncPeriod, list[SchemaBeaconAPI.SyncDuty]]


def index_duties_by_slot[
    T: (
        SchemaBeaconAPI.AttesterDutyWithSelectionProof,
        SchemaBeaconAPI.ProposerDuty,
        SchemaBeaconAPI.PtcDuty,
    )
](
    duties: Iterable[T],
) -> dict[Slot, set[T]]:
    indexed: defaultdict[Slot, set[T]] = defaultdict(set)
    for duty in duties:
        indexed[int(duty.slot)].add(duty)
    return indexed
