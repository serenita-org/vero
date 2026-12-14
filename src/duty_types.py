from schemas import SchemaBeaconAPI
from spec.common import Epoch, Slot

AttesterDuties = dict[
    Epoch, dict[Slot, set[SchemaBeaconAPI.AttesterDutyWithSelectionProof]]
]
